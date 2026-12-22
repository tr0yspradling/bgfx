#pragma once

#include "lighting.inl"
#include <bit>
#include <cstring>

namespace bgfx::pbr::detail
{
    // Schema 1 is deliberately narrower than a general KTX reader. Lengths
    // and cursor advances come only from the supported fixed layouts.
    struct EnvironmentLayout
    {
        uint32_t internal, width, height, faces, levels, stride;

        constexpr uint32_t faceBytes(unsigned _level) const
        {
            return (width >> _level)*(height >> _level)*stride;
        }

        constexpr uint32_t bytes() const
        {
            uint32_t count = 64;
            for (unsigned i = 0; i < levels; ++i)
                count += 4 + faces*faceBytes(i);
            return count;
        }
    };

    constexpr EnvironmentLayout kLayouts[EnvironmentTextureCount] = {
        {0x881a,512,512,6,10,8}, {0x881a,32,32,6,1,8}, {0x881a,256,256,6,7,8},
        {0x8814,256,256,1,1,16}, {0x822e,512,128,1,1,4},
    };

    inline uint32_t littleWord(const uint8_t* _p)
    {
        return uint32_t(_p[0]) | uint32_t(_p[1])<<8 | uint32_t(_p[2])<<16 | uint32_t(_p[3])<<24;
    }

    inline float littleFloat(const uint8_t* _p)
    {
        return std::bit_cast<float>(littleWord(_p));
    }

    template<size_t Count>
    inline bool sameWords(const uint8_t* _p, const uint32_t (&_values)[Count])
    {
        for (unsigned i = 0; i < Count; ++i)
            if (littleWord(_p+i*4) != _values[i])
                return false;
        return true;
    }

    inline bool validateCubeValues(const uint8_t* _p, uint32_t _bytes)
    {
        for (uint32_t i = 0; i < _bytes; i += 8)
        {
            for (unsigned c = 0; c < 6; c += 2)
            {
                const uint32_t word = _p[i+c] | uint32_t(_p[i+c+1])<<8;
                if (word >= 0x7c00 && word != 0x8000) // Allow either sign of zero.
                    return false;
            }
            if (_p[i+6] || _p[i+7] != 0x3c)
                return false;
        }
        return true;
    }

    inline bool validateTexture(const uint8_t* _p, unsigned _role, bool _compact)
    {
        const auto& layout = kLayouts[_role];
        const bool cube = layout.faces == 6;
        const uint32_t channels = _role == CompactTable ? 0x1903 : 0x1908;
        const uint32_t header[] = {
            0x58544bab,0xbb313120,0x0a1a0a0d,0x04030201,
            cube ? 0x140bu : 0x1406u,cube ? 2u : 4u,channels,layout.internal,channels,
            layout.width,layout.height,0,0,layout.faces,layout.levels,0
        };
        if (!sameWords(_p,header))
            return false;
        _p += sizeof(header);
        for (uint32_t j = 0; j < layout.levels; ++j)
        {
            const uint32_t face = layout.faceBytes(j);
            if (littleWord(_p) != face)
                return false;
            _p += 4;
            if (cube)
            {
                if (!validateCubeValues(_p,face*layout.faces))
                    return false;
            }
            else if (_role == BasisTable)
            {
                if (!validBasisValues([&](unsigned i) { return littleFloat(_p+4*i); }, true))
                    return false;
            }
            else
            {
                bool positive = false;
                for (uint32_t i = 0; i < face; i += 4)
                {
                    const float value = littleFloat(_p+i);
                    if (!normalized(value))
                        return false;
                    positive |= value > 0;
                }
                if (positive != _compact)
                    return false;
            }
            _p += face*layout.faces;
        }
        return true;
    }

    inline bool environmentLight(const uint8_t* _p, EnvironmentInfo& _info)
    {
        bool hasPeak = false;
        for (unsigned i = 0; i < 3; ++i)
        {
            const float axis = littleFloat(_p+4*i);
            const float peak = littleFloat(_p+16+4*i);
            if (!(axis >= -1 && axis <= 1 && peak >= 0 && peak <= 65504))
                return false;
            _info.axis[i] = axis;
            _info.peak[i] = peak;
            hasPeak |= peak > 0;
        }
        const double length2 = inner(_info.axis,_info.axis);
        const float k = littleFloat(_p+12);
        _info.sharpness = k;
        return k == 0 ? !hasPeak && length2 == 0
            : k >= 4096 && k <= 65536 && hasPeak && std::abs(length2-1) < 1.e-6;
    }

    // Schema, material, coordinates, diffuse, specular, basis, sampler,
    // profile, compact emitter convention and number of payloads.
    constexpr uint32_t kEnvironmentVersions[] = {1,1,1,2,2,2,2,1,1,EnvironmentTextureCount};

    inline bool checkEnvironment(const EnvironmentPackage& _package, const EnvironmentIdentity& _expected,
                                 EnvironmentSlot& _out)
    {
        auto matches = [&](PackageBytes bytes, uint32_t required, const uint8_t* sha)
        {
            uint8_t result[32]{};
            return bytes.size == required && bytes.data && _package.sha256(bytes.data,required,result)
                && !std::memcmp(result,sha,32);
        };
        const uint8_t* p = _package.index.data;
        if (!_package.sha256 || !matches(_package.index,436,_expected.indexSha256)
        ||  std::memcmp(p,"PBRENV01",8) || !sameWords(p+8,kEnvironmentVersions) || std::memcmp(p+48,_expected.key,32))
            return false;
        for (unsigned i = 0; i < 7; ++i)
            if (littleFloat(p+80+4*i) != float(.06+.94*i/6))
                return false;
        if (!environmentLight(p+108,_out.info))
            return false;
        p += 136;
        for (unsigned i = 0; i < EnvironmentTextureCount; ++i, p += 60)
        {
            const auto& l = kLayouts[i];
            const uint32_t fields[] = {i+1,l.internal,l.width,l.height,l.faces,l.levels,l.bytes()};
            const auto bytes = _package.textures[i];
            if (!sameWords(p,fields) || !matches(bytes,l.bytes(),p+28)
            ||  !validateTexture(bytes.data,i,_out.info.sharpness > 0))
                return false;
            if (i == BasisTable)
                std::memcpy(_out.basisDigest,p+28,32);
        }
        _out.info.identity = _expected;
        return true;
    }

    inline bool environmentSupported(const Caps& _caps)
    {
        return _caps.limits.maxTextureSize >= 512 && _caps.limits.maxTextureSamplers >= 7
            && _caps.limits.maxTextures >= EnvironmentTextureCount
            && (_caps.formats[TextureFormat::RGBA16F] & BGFX_CAPS_FORMAT_TEXTURE_CUBE)
            && (_caps.formats[TextureFormat::RGBA32F] & BGFX_CAPS_FORMAT_TEXTURE_2D)
            && (_caps.formats[TextureFormat::R32F] & BGFX_CAPS_FORMAT_TEXTURE_2D)
            && isTextureValid(0,true,1,TextureFormat::RGBA16F,BGFX_TEXTURE_NONE)
            && isTextureValid(0,false,1,TextureFormat::RGBA32F,BGFX_TEXTURE_NONE)
            && isTextureValid(0,false,1,TextureFormat::R32F,BGFX_TEXTURE_NONE);
    }

    inline bool uploadEnvironment(Context& _ctx, EnvironmentSlot& _next, const EnvironmentPackage& _package)
    {
        for (const auto& slot : _ctx.environments)
        {
            if (isValid(slot.info.textures[BasisTable]) && !std::memcmp(_next.basisDigest,slot.basisDigest,32))
            {
                _next.info.textures[BasisTable] = slot.info.textures[BasisTable];
                break;
            }
        }
        for (unsigned i = 0; i < EnvironmentTextureCount; ++i)
        {
            TextureHandle& handle = _next.info.textures[i];
            if (isValid(handle))
                continue;
            const PackageBytes bytes = _package.textures[i];
            const auto* data = bgfx::copy(bytes.data,bytes.size);
            if (!data)
                return false;
            // createTexture consumes data on both success and failure. At
            // this pin TextureInfo describes the full possible mip chain.
            // The validated KTX header determines the stored level count.
            handle = createTexture(data,BGFX_TEXTURE_NONE);
            if (!isValid(handle))
                return false;
        }
        return true;
    }
}

namespace bgfx::pbr
{
    ValidationStatus validateEnvironment(const EnvironmentPackage& _package, const EnvironmentIdentity& _expected)
    {
        detail::EnvironmentSlot candidate{};
        return detail::checkEnvironment(_package,_expected,candidate)
            ? ValidationStatus::Ok : ValidationStatus::InvalidResource;
    }

    ValidationStatus replaceEnvironment(Context& _ctx, const EnvironmentPackage& _package,
                                        const EnvironmentIdentity& _expected, EnvironmentRef& _inOut)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (_ctx.recording)
            return ValidationStatus::InvalidState;
        uint16_t index = _inOut.slot;
        if (!_inOut.epoch && !_inOut.generation && index == UINT16_MAX)
        {
            for (index = 0; index < detail::kEnvironmentSlots; ++index)
            {
                const auto& slot = _ctx.environments[index];
                if (!isValid(slot.info.textures[SourceCube]) && slot.generation != UINT32_MAX)
                    break;
            }
            if (index == detail::kEnvironmentSlots)
                return ValidationStatus::AllocationFailed;
        }
        else if (!detail::environmentSlot(_ctx,_inOut))
            return ValidationStatus::StaleHandle;

        auto& slot = _ctx.environments[index];
        if (slot.generation == UINT32_MAX)
            return ValidationStatus::AllocationFailed;
        detail::EnvironmentSlot next{};
        if (!detail::checkEnvironment(_package,_expected,next))
            return ValidationStatus::InvalidResource;
        if (!detail::environmentSupported(_ctx.caps))
            return ValidationStatus::UnsupportedColor;
        if (!detail::uploadEnvironment(_ctx,next,_package))
        {
            detail::retireEnvironment(_ctx,next);
            return ValidationStatus::AllocationFailed;
        }
        auto prior = slot;
        next.generation = slot.generation+1;
        slot = next;
        _inOut = {_ctx.epoch,slot.generation,index};
        detail::retireEnvironment(_ctx,prior);
        return ValidationStatus::Ok;
    }

    ValidationStatus inspectEnvironment(Context& _ctx, EnvironmentRef _ref, EnvironmentInfo& _out)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        const auto* slot = detail::environmentSlot(_ctx,_ref);
        if (!slot)
            return ValidationStatus::StaleHandle;
        _out = slot->info;
        return ValidationStatus::Ok;
    }

    ValidationStatus destroyEnvironment(Context& _ctx, EnvironmentRef _ref)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (_ctx.recording)
            return ValidationStatus::InvalidState;
        auto* slot = detail::environmentSlot(_ctx,_ref);
        if (!slot)
            return ValidationStatus::StaleHandle;
        detail::retireEnvironment(_ctx,*slot);
        return ValidationStatus::Ok;
    }
}
