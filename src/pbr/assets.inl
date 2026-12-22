#pragma once

#include "asset_reader.inl"

namespace bgfx::pbr::detail
{
    bool assetCapacity(const VertexLayout& _layout, uint32_t _textures);
}

namespace bgfx::pbr::detail::asset
{
    inline AssetSlot* lookup(Context& _ctx, AssetRef _ref)
    {
        if (_ref.epoch != _ctx.epoch || _ref.slot >= kAssetSlots)
            return nullptr;
        auto& slot = _ctx.assets[_ref.slot];
        return slot.active && slot.generation == _ref.generation ? &slot : nullptr;
    }

    inline bool supported(const Caps& _caps, const AssetInfo& _info)
    {
        const auto& limits = _caps.limits;
        if (std::endian::native != std::endian::little || !(_caps.supported & BGFX_CAPS_INDEX32)
        || !limits.maxVertexBuffers || !limits.maxIndexBuffers || !limits.maxVertexLayouts
        || !limits.maxVertexStreams || limits.maxVertexAttributes < 6)
            return false;
        if (!_info.textureCount)
            return true;
        if (!limits.maxTextureLayers || _info.textureCount > limits.maxTextures
        || !(_caps.formats[TextureFormat::RGBA32F] & BGFX_CAPS_FORMAT_TEXTURE_2D)
        || !isTextureValid(0, false, 1, TextureFormat::RGBA32F, BGFX_TEXTURE_NONE))
            return false;
        for (uint32_t i = 0; i < _info.textureCount; ++i)
            if (_info.textures[i].width > limits.maxTextureSize || _info.textures[i].height > limits.maxTextureSize)
                return false;
        return true;
    }

    inline ValidationStatus upload(Context& _ctx, const Reader& _reader, AssetStorage& _next)
    {
        const auto* sections = _reader.sections;
        const auto& vertices = sections[Vertices];
        const auto& indices = sections[Indices];
        auto& info = _next.info;
        if (!supported(_ctx.caps,info))
            return ValidationStatus::InvalidResource;

        VertexLayout layout;
        layout.begin(_ctx.caps.rendererType)
            .add(Attrib::Position, 3, AttribType::Float)
            .add(Attrib::Normal, 3, AttribType::Float)
            .add(Attrib::Tangent, 4, AttribType::Float)
            .add(Attrib::TexCoord0, 2, AttribType::Float)
            .add(Attrib::TexCoord1, 2, AttribType::Float)
            .add(Attrib::Color0, 4, AttribType::Float)
            .end();
        if (layout.getStride() != vertices.stride || !assetCapacity(layout,info.textureCount))
            return ValidationStatus::AllocationFailed;

        const Memory* data = bgfx::copy(vertices.data, vertices.size);
        if (!data)
            return ValidationStatus::AllocationFailed;
        info.vertices = createVertexBuffer(data, layout);
        if (!isValid(info.vertices))
            return ValidationStatus::AllocationFailed;
        data = bgfx::copy(indices.data, indices.size);
        if (!data)
            return ValidationStatus::AllocationFailed;
        info.indices = createIndexBuffer(data, BGFX_BUFFER_INDEX32);
        if (!isValid(info.indices))
            return ValidationStatus::AllocationFailed;

        uint32_t mip = 0;
        for (uint32_t i = 0; i < info.textureCount; ++i)
        {
            // Create without initial bytes. Arbitrary linear texels must
            // never be interpreted as a video decoder descriptor.
            AssetTexture& t = _next.textures[i];
            t.handle = createTexture2D(uint16_t(t.width), uint16_t(t.height), t.levels > 1,
                                       1, TextureFormat::RGBA32F, BGFX_TEXTURE_NONE);
            if (!isValid(t.handle))
                return ValidationStatus::AllocationFailed;
            for (uint8_t j = 0; j < t.levels; ++j, ++mip)
            {
                const uint8_t* m = sections[Mips].at(mip);
                data = bgfx::copy(sections[Pixels].data+littleWord(m+8), littleWord(m+12));
                if (!data)
                    return ValidationStatus::AllocationFailed;
                updateTexture2D(t.handle, 0, j, 0, 0, uint16_t(littleWord(m)), uint16_t(littleWord(m+4)), data);
            }
        }
        return deviceLost(_ctx) ? ValidationStatus::DeviceLost : ValidationStatus::Ok;
    }
}

namespace bgfx::pbr
{
    ValidationStatus loadAsset(Context& _ctx, PackageBytes _package, AssetRef& _out)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (_ctx.recording || _out.epoch || _out.generation || _out.slot != UINT16_MAX)
            return ValidationStatus::InvalidState;

        uint16_t index = 0;
        for (; index < detail::kAssetSlots; ++index)
            if (!_ctx.assets[index].active && _ctx.assets[index].generation != UINT32_MAX)
                break;
        if (index == detail::kAssetSlots)
            return ValidationStatus::AllocationFailed;

        std::unique_ptr<detail::AssetStorage> next(new (std::nothrow) detail::AssetStorage);
        if (!next)
            return ValidationStatus::AllocationFailed;
        detail::asset::Reader reader;
        const auto checked = reader.read(_package, *next);
        if (checked != ValidationStatus::Ok)
            return checked;
        const auto uploaded = detail::asset::upload(_ctx, reader, *next);
        if (uploaded != ValidationStatus::Ok)
            return uploaded;

        auto& slot = _ctx.assets[index];
        slot.active = std::move(next);
        _out = {_ctx.epoch, ++slot.generation, index};
        return ValidationStatus::Ok;
    }

    ValidationStatus inspectAsset(Context& _ctx, AssetRef _ref, AssetInfo& _out)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        const auto* slot = detail::asset::lookup(_ctx,_ref);
        if (!slot)
            return ValidationStatus::StaleHandle;
        _out = slot->active->info;
        return ValidationStatus::Ok;
    }

    ValidationStatus destroyAsset(Context& _ctx, AssetRef& _ref)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (_ctx.recording)
            return ValidationStatus::InvalidState;
        auto* slot = detail::asset::lookup(_ctx,_ref);
        if (!slot)
            return ValidationStatus::StaleHandle;
        slot->active.reset();
        _ref = {};
        return ValidationStatus::Ok;
    }
}
