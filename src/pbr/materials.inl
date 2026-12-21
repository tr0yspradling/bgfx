#pragma once

#include "resources.inl"
#include <cmath>

namespace bgfx::pbr::detail
{
    inline bool normalized(float _x)
    {
        return _x >= 0.0f && _x <= 1.0f;
    }

    inline bool channels(const float (&_rgba)[4])
    {
        for (float x : _rgba)
            if (!normalized(x))
                return false;
        return true;
    }

    inline bool factors(const Material& _material)
    {
        return channels(_material.baseColor) && normalized(_material.metallic)
            && normalized(_material.roughness);
    }

    inline float linearChannel(float _encoded)
    {
        return _encoded <= 0.04045f ? _encoded / 12.92f
                                    : std::pow((_encoded + 0.055f) / 1.055f, 2.4f);
    }

    inline ValidationStatus mapFlags(Context& _ctx, Extent _size, MaterialMap _usage, uint64_t& _flags)
    {
        if (deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (_ctx.recording)
            return ValidationStatus::InvalidState;
        const uint32_t limit = _ctx.caps.limits.maxTextureSize;
        if (!_size.width || !_size.height || _size.width > limit || _size.height > limit
        ||  _size.width > UINT16_MAX || _size.height > UINT16_MAX
        ||  (_usage != MaterialMap::BaseColor && _usage != MaterialMap::MetallicRoughness))
            return ValidationStatus::InvalidResource;
        const bool color = _usage == MaterialMap::BaseColor;
        _flags = color ? BGFX_TEXTURE_SRGB : BGFX_TEXTURE_NONE;
        const uint32_t required = BGFX_CAPS_FORMAT_TEXTURE_2D | (color ? BGFX_CAPS_FORMAT_TEXTURE_2D_SRGB : 0);
        if ((_ctx.caps.formats[TextureFormat::RGBA8] & required) != required
        ||  !isTextureValid(0, false, 1, TextureFormat::RGBA8, _flags))
            return ValidationStatus::InvalidResource;
        return ValidationStatus::Ok;
    }

    inline MaterialSlot* materialSlot(Context& _ctx, MaterialRef _id)
    {
        if (_id.epoch != _ctx.epoch || _id.slot >= kMaterialSlots)
            return nullptr;
        MaterialSlot& slot = _ctx.materials[_id.slot];
        return slot.occupied && slot.generation == _id.generation ? &slot : nullptr;
    }

    inline bool absent(TextureRef _map)
    {
        return _map.slot == UINT16_MAX && _map.generation == 0 && _map.epoch == 0;
    }

    inline ValidationStatus checkMap(Context& _ctx, TextureRef _ref, MaterialMap _usage)
    {
        if (absent(_ref))
            return ValidationStatus::Ok;
        const auto* slot = lookup(_ctx, _ref);
        if (!slot)
            return ValidationStatus::StaleHandle;
        if (!slot->materialMap || slot->usage != _usage || !isValid(slot->handle))
            return ValidationStatus::InvalidResource;
        return ValidationStatus::Ok;
    }

    inline ValidationStatus checkMaterial(Context& _ctx, const Material& _value)
    {
        if (!factors(_value))
            return ValidationStatus::InvalidResource;
        const auto status = checkMap(_ctx, _value.baseColorMap, MaterialMap::BaseColor);
        return status != ValidationStatus::Ok ? status
            : checkMap(_ctx, _value.metallicRoughnessMap, MaterialMap::MetallicRoughness);
    }

    // Both sides have already been validated. A material pins its texture
    // slots for its entire lifetime, so freezing the slots freezes a frame.
    inline void replaceMaterial(Context& _ctx, MaterialSlot& _slot, const Material& _next)
    {
        if (!absent(_slot.value.baseColorMap))
            --_ctx.textures[_slot.value.baseColorMap.slot].users;
        if (!absent(_slot.value.metallicRoughnessMap))
            --_ctx.textures[_slot.value.metallicRoughnessMap.slot].users;
        _slot.value = _next;
        if (!absent(_next.baseColorMap))
            ++_ctx.textures[_next.baseColorMap.slot].users;
        if (!absent(_next.metallicRoughnessMap))
            ++_ctx.textures[_next.metallicRoughnessMap.slot].users;
    }
}

namespace bgfx::pbr
{
    ValidationStatus evaluateMaterial(const Material& _m, const MaterialTexels& _t, MaterialInputs& _out)
    {
        if (!detail::factors(_m) || !detail::channels(_t.baseColorSrgb)
        ||  !detail::channels(_t.metallicRoughness))
            return ValidationStatus::InvalidResource;
        double length2 = 0;
        for (double x : _t.normal)
            length2 += x*x;
        if (!std::isfinite(length2) || length2 < 1e-12)
            return ValidationStatus::InvalidResource;
        const double inverse = 1/std::sqrt(length2);
        for (unsigned i = 0; i < 3; ++i)
        {
            _out.normal[i] = float(_t.normal[i]*inverse);
            _out.baseColor[i] = _m.baseColor[i]*detail::linearChannel(_t.baseColorSrgb[i]);
        }
        _out.baseColor[3] = _m.baseColor[3]*_t.baseColorSrgb[3];
        _out.metallic = _m.metallic*_t.metallicRoughness[2];
        _out.roughness = _m.roughness*_t.metallicRoughness[1];
        _out.effectiveRoughness = _out.roughness < 0.06f ? 0.06f : _out.roughness;
        _out.ggxAlpha = _out.effectiveRoughness*_out.effectiveRoughness;
        return ValidationStatus::Ok;
    }

    ValidationStatus registerMaterialTexture(Context& _ctx, TextureHandle _handle, Extent _size,
                                             MaterialMap _usage, TextureRef& _out)
    {
        uint64_t flags;
        auto status = detail::mapFlags(_ctx, _size, _usage, flags);
        if (status != ValidationStatus::Ok)
            return status;
        status = registerTexture(_ctx, _handle, _out);
        if (status == ValidationStatus::Ok)
        {
            auto& slot = _ctx.textures[_out.slot];
            slot.materialMap = true;
            slot.usage = _usage;
        }
        return status;
    }

    ValidationStatus completeMaterialTexture(Context& _ctx, TextureRef _ref, MaterialMap _usage,
                                             uint16_t _width, uint16_t _height,
                                             const void* _rgba8, uint32_t _bytes)
    {
        uint64_t flags;
        auto status = detail::mapFlags(_ctx, {_width,_height}, _usage, flags);
        if (status != ValidationStatus::Ok)
            return status;
        status = detail::upload(_ctx, _ref, _width, _height, _rgba8, _bytes, flags);
        if (status == ValidationStatus::Ok)
        {
            auto& slot = _ctx.textures[_ref.slot];
            slot.materialMap = true;
            slot.usage = _usage;
        }
        return status;
    }

    ValidationStatus createMaterial(Context& _ctx, const Material& _value, MaterialRef& _out)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (_ctx.recording)
            return ValidationStatus::InvalidState;
        const auto status = detail::checkMaterial(_ctx, _value);
        if (status != ValidationStatus::Ok)
            return status;
        for (uint16_t i=0; i<detail::kMaterialSlots; ++i)
        {
            auto& slot = _ctx.materials[i];
            if (!slot.occupied && slot.generation != UINT32_MAX)
            {
                detail::replaceMaterial(_ctx, slot, _value);
                slot.occupied = true;
                _out = {_ctx.epoch, ++slot.generation, i};
                return ValidationStatus::Ok;
            }
        }
        return ValidationStatus::AllocationFailed;
    }

    ValidationStatus updateMaterial(Context& _ctx, MaterialRef _ref, const Material& _value)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (_ctx.recording)
            return ValidationStatus::InvalidState;
        auto* slot = detail::materialSlot(_ctx, _ref);
        if (!slot)
            return ValidationStatus::StaleHandle;
        const auto status = detail::checkMaterial(_ctx, _value);
        if (status == ValidationStatus::Ok)
            detail::replaceMaterial(_ctx, *slot, _value);
        return status;
    }

    ValidationStatus inspectMaterial(Context& _ctx, MaterialRef _ref, Material& _out)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        const auto* slot = detail::materialSlot(_ctx, _ref);
        if (!slot)
            return ValidationStatus::StaleHandle;
        _out = slot->value;
        return ValidationStatus::Ok;
    }

    ValidationStatus destroyMaterial(Context& _ctx, MaterialRef _ref)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (_ctx.recording)
            return ValidationStatus::InvalidState;
        auto* slot = detail::materialSlot(_ctx, _ref);
        if (!slot)
            return ValidationStatus::StaleHandle;
        detail::replaceMaterial(_ctx, *slot, {});
        slot->occupied = false;
        return ValidationStatus::Ok;
    }
}
