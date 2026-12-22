#pragma once

#include <bgfx/pbr.h>
#include <memory>

namespace bgfx::pbr
{
    namespace detail
    {
        enum class Ownership { Empty, Pending, Borrowed, Owned };

        struct TextureSlot
        {
            TextureHandle handle = BGFX_INVALID_HANDLE;
            uint32_t generation = 0;
            Ownership ownership = Ownership::Empty;
            bool materialMap = false;
            MaterialMap usage = MaterialMap::BaseColor;
            uint16_t users = 0;
        };

        constexpr uint16_t kTextureSlots = 64;
        constexpr uint16_t kMaterialSlots = 256;

        constexpr uint16_t kSurfaceSlots = 64;
        struct SurfaceSlot
        {
            VertexBufferHandle vertices = BGFX_INVALID_HANDLE;
            uint32_t count = 0;
            uint32_t generation = 0;
        };

        struct LightingPipeline
        {
            ProgramHandle program = BGFX_INVALID_HANDLE;
            TextureHandle white = BGFX_INVALID_HANDLE;
            TextureHandle table = BGFX_INVALID_HANDLE;
            bool packaged = false;
            UniformHandle local = BGFX_INVALID_HANDLE;
            enum Index
            {
                Base, Data, Basis, Paint, Material, Eye, Light, Lux, Sky,
                Source, Irradiance, Specular, Compact, Rotation, Sun, Peak, Count
            };
            UniformHandle uniforms[Count];

            LightingPipeline()
            {
                for (auto& h : uniforms)
                    h = BGFX_INVALID_HANDLE;
            }
        };

        inline void retire(const LightingPipeline& _pipeline)
        {
            if (isValid(_pipeline.local))
                bgfx::destroy(_pipeline.local);
            for (auto h : _pipeline.uniforms)
                if (isValid(h))
                    bgfx::destroy(h);
            if (isValid(_pipeline.white))
                bgfx::destroy(_pipeline.white);
            if (isValid(_pipeline.table))
                bgfx::destroy(_pipeline.table);
        }

        struct LocalLights
        {
            static constexpr uint16_t vectors = 3*kMaxLocalLights;
            float data[vectors][4]{};
            uint32_t count = 0;
        };

        constexpr uint16_t kEnvironmentSlots = 8;
        struct EnvironmentSlot
        {
            EnvironmentInfo info{};
            uint32_t generation = 0;
            uint8_t basisDigest[32]{};
        };

        struct MaterialSlot
        {
            Material value{};
            uint32_t generation = 0;
            bool occupied = false;
        };

        // Only a complete scene is reachable through the context. The same
        // ownership path handles interrupted uploads and normal retirement.
        constexpr uint16_t kAssetSlots = 8;
        struct AssetStorage
        {
            AssetInfo info{};
            std::unique_ptr<AssetPrimitive[]> primitives;
            std::unique_ptr<AssetInstance[]> instances;
            std::unique_ptr<AssetMaterial[]> materials;
            std::unique_ptr<AssetTexture[]> textures;
            PunctualLight lights[1+kMaxLocalLights]{};

            ~AssetStorage()
            {
                if (textures)
                    for (uint32_t i = info.textureCount; i > 0; --i)
                        if (isValid(textures[i-1].handle))
                            bgfx::destroy(textures[i-1].handle);
                if (isValid(info.indices))
                    bgfx::destroy(info.indices);
                if (isValid(info.vertices))
                    bgfx::destroy(info.vertices);
            }
        };

        struct AssetSlot
        {
            std::unique_ptr<AssetStorage> active;
            uint32_t generation = 0;
        };
    }

    struct Context
    {
        Caps caps;
        uint64_t epoch;
        detail::TextureSlot textures[detail::kTextureSlots]{};
        detail::MaterialSlot materials[detail::kMaterialSlots]{};
        detail::SurfaceSlot surfaces[detail::kSurfaceSlots]{};
        detail::EnvironmentSlot environments[detail::kEnvironmentSlots]{};
        detail::AssetSlot assets[detail::kAssetSlots]{};
        detail::LightingPipeline pipeline{};
        Lighting lighting{};
        detail::LocalLights local{};
        bool lit = false;
        FrameTargets targets{};
        TextureFormat::Enum colorFormat = TextureFormat::RGBA16F;
        bool borrowed = false;
        bool recording = false;
        ViewId scene = 0;
    };
}

namespace bgfx::pbr::detail
{
    inline EnvironmentSlot* environmentSlot(Context& _ctx, EnvironmentRef _ref)
    {
        if (_ref.epoch != _ctx.epoch || _ref.slot >= kEnvironmentSlots)
            return nullptr;
        EnvironmentSlot& slot = _ctx.environments[_ref.slot];
        return isValid(slot.info.textures[SourceCube]) && slot.generation == _ref.generation ? &slot : nullptr;
    }

    inline void retireEnvironment(Context& _ctx, EnvironmentSlot& _slot)
    {
        // Unpublish before finding other owners of the same immutable lookup.
        EnvironmentInfo old = _slot.info;
        _slot.info = {};
        for (const auto& other : _ctx.environments)
            if (other.info.textures[BasisTable].idx == old.textures[BasisTable].idx)
                old.textures[BasisTable] = BGFX_INVALID_HANDLE;
        for (TextureHandle h : old.textures)
            if (isValid(h))
                bgfx::destroy(h);
    }

    inline bool sameDevice(const Caps& _expected)
    {
        const auto* live = bgfx::getCaps();
        return live && live->rendererType == _expected.rendererType
            && live->vendorId == _expected.vendorId && live->deviceId == _expected.deviceId;
    }

    inline bool deviceLost(Context& _ctx)
    {
        // bgfx changes the live renderer to Noop after device removal.
        // Latch failure so a later reinitialization cannot revive old slots.
        if (_ctx.epoch && sameDevice(_ctx.caps))
            return false;
        _ctx.epoch = 0;
        _ctx.recording = false;
        return true;
    }

    inline TextureSlot* lookup(Context& _ctx, TextureRef _ref)
    {
        if (_ref.epoch != _ctx.epoch || _ref.slot >= kTextureSlots)
            return nullptr;
        TextureSlot& slot = _ctx.textures[_ref.slot];
        return slot.generation == _ref.generation && slot.ownership != Ownership::Empty ? &slot : nullptr;
    }

    inline ValidationStatus resolveTexture(Context& _ctx, TextureRef _ref, TextureHandle& _out)
    {
        const TextureSlot* slot = lookup(_ctx, _ref);
        if (!slot)
            return ValidationStatus::StaleHandle;
        if (slot->ownership == Ownership::Pending)
            return ValidationStatus::InvalidResource;
        _out = slot->handle;
        return ValidationStatus::Ok;
    }

    inline void retire(TextureSlot& _slot)
    {
        if (_slot.ownership == Ownership::Owned)
            bgfx::destroy(_slot.handle);
        _slot.handle = BGFX_INVALID_HANDLE;
        _slot.ownership = Ownership::Empty;
        _slot.materialMap = false;
        _slot.users = 0;
    }

    inline bool canImport(const Context& _ctx, TextureHandle _handle)
    {
        if (!isValid(_handle) || _handle.idx >= _ctx.caps.limits.maxTextures
        ||  _ctx.pipeline.white.idx == _handle.idx || _ctx.pipeline.table.idx == _handle.idx
        ||  _ctx.targets.color.idx == _handle.idx || _ctx.targets.depth.idx == _handle.idx)
            return false;
        for (const auto& env : _ctx.environments)
            for (TextureHandle h : env.info.textures)
                if (h.idx == _handle.idx)
                    return false;
        for (const auto& slot : _ctx.assets)
            if (slot.active)
                for (uint32_t i = 0; i < slot.active->info.textureCount; ++i)
                    if (slot.active->textures[i].handle.idx == _handle.idx)
                        return false;
        for (const TextureSlot& slot : _ctx.textures)
            if (slot.handle.idx == _handle.idx)
                return false;
        return true;
    }
}

namespace bgfx::pbr
{
    ValidationStatus reserveTexture(Context& _ctx, TextureRef& _out)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (_ctx.recording)
            return ValidationStatus::InvalidState;
        for (uint16_t ii = 0; ii < detail::kTextureSlots; ++ii)
        {
            detail::TextureSlot& slot = _ctx.textures[ii];
            // Never allow generation wrap to revive a released handle.
            if (slot.ownership == detail::Ownership::Empty && slot.generation != UINT32_MAX)
            {
                slot.ownership = detail::Ownership::Pending;
                _out = {_ctx.epoch, ++slot.generation, ii};
                return ValidationStatus::Ok;
            }
        }
        return ValidationStatus::AllocationFailed;
    }

    ValidationStatus registerTexture(Context& _ctx, TextureHandle _handle, TextureRef& _out)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (_ctx.recording)
            return ValidationStatus::InvalidState;
        if (!detail::canImport(_ctx, _handle))
            return ValidationStatus::InvalidResource;
        const ValidationStatus result = reserveTexture(_ctx, _out);
        if (result == ValidationStatus::Ok)
        {
            detail::TextureSlot& slot = _ctx.textures[_out.slot];
            slot.handle = _handle;
            slot.ownership = detail::Ownership::Borrowed;
        }
        return result;
    }

}

namespace bgfx::pbr::detail
{
    inline ValidationStatus upload(Context& _ctx, TextureRef _ref, uint16_t _width, uint16_t _height,
                                   const void* _rgba8, uint32_t _bytes, uint64_t _flags)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (_ctx.recording)
            return ValidationStatus::InvalidState;
        detail::TextureSlot* slot = detail::lookup(_ctx, _ref);
        if (!slot)
            return ValidationStatus::StaleHandle;
        if (slot->ownership != detail::Ownership::Pending)
            return ValidationStatus::InvalidState;
        const uint32_t limit = _ctx.caps.limits.maxTextureSize;
        if (!_rgba8 || !_width || !_height || _width > limit || _height > limit
        ||  uint64_t(_width) * _height * 4 != _bytes
        ||  !isTextureValid(0, false, 1, TextureFormat::RGBA8, _flags))
            return ValidationStatus::InvalidResource;

        // Allocate before copying. A rejected handle cannot strand upload
        // memory, and arbitrary pixels cannot be mistaken for a video header.
        TextureHandle texture = createTexture2D(_width, _height, false, 1, TextureFormat::RGBA8, _flags);
        if (!isValid(texture))
            return ValidationStatus::AllocationFailed;
        const Memory* data = bgfx::copy(_rgba8, _bytes);
        if (!data)
        {
            bgfx::destroy(texture);
            return ValidationStatus::AllocationFailed;
        }
        updateTexture2D(texture, 0, 0, 0, 0, _width, _height, data);
        slot->handle = texture;
        slot->ownership = detail::Ownership::Owned;
        return ValidationStatus::Ok;
    }

}

namespace bgfx::pbr
{
    ValidationStatus completeTexture(Context& _ctx, TextureRef _ref, uint16_t _width, uint16_t _height,
                                     const void* _rgba8, uint32_t _bytes)
    {
        return detail::upload(_ctx, _ref, _width, _height, _rgba8, _bytes, BGFX_TEXTURE_NONE);
    }

    ValidationStatus release(Context& _ctx, TextureRef _ref)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (_ctx.recording)
            return ValidationStatus::InvalidState;
        detail::TextureSlot* slot = detail::lookup(_ctx, _ref);
        if (!slot)
            return ValidationStatus::StaleHandle;
        if (slot->users != 0)
            return ValidationStatus::InvalidState;
        detail::retire(*slot);
        return ValidationStatus::Ok;
    }
}
