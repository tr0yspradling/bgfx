#pragma once

#include <bgfx/pbr.h>

namespace bgfx::pbr::detail
{
    // Supply a snapshot only for a live device. Never call getCaps() to test
    // initialization. A live Noop backend and a missing device are distinct.
    inline ValidationStatus checkDevice(const Caps* _caps)
    {
#if !defined(BGFX_CONFIG_PBR) || !BGFX_CONFIG_PBR
        (void)_caps;
        return ValidationStatus::Disabled;
#else
        if (nullptr == _caps)
        {
            return ValidationStatus::DeviceNotInitialized;
        }
        if (RendererType::Noop == _caps->rendererType || RendererType::Count == _caps->rendererType)
        {
            return ValidationStatus::UnsupportedRenderer;
        }
        return ValidationStatus::Ok;
#endif
    }

    // Keep publication, resource operations and command recording behind
    // the commit boundary. Neither preflight owns any persistent state.
    template<typename Commit>
    [[nodiscard]] ValidationStatus createChecked(const Caps* _caps, bool _registered, Commit&& _commit)
    {
        const ValidationStatus status = checkDevice(_caps);
        if (ValidationStatus::Ok != status)
        {
            return status;
        }
        if (_registered)
        {
            return ValidationStatus::DuplicateContext;
        }
        return _commit();
    }

    template<typename Commit>
    [[nodiscard]] ValidationStatus prepareChecked(const Caps* _caps, const FramePlan& _plan, Commit&& _commit,
                                                 TextureFormat::Enum _format = TextureFormat::RGBA16F)
    {
        const ValidationStatus status = checkDevice(_caps);
        if (ValidationStatus::Ok != status)
        {
            return status;
        }

        const Caps::Limits& limits = _caps->limits;
        if (nullptr == _plan.views || 0 == _plan.count || _plan.count > limits.maxViews)
        {
            return ValidationStatus::InvalidViewCount;
        }
        if (_plan.sceneIndex >= _plan.count)
        {
            return ValidationStatus::ViewOutOfRange;
        }

        // Small mixed-frame layout in host execution order. Never sort or remap.
        for (uint16_t ii = 0; ii < _plan.count; ++ii)
        {
            const ViewId id = _plan.views[ii];
            if (id >= limits.maxViews)
            {
                return ValidationStatus::ViewOutOfRange;
            }
            for (uint16_t jj = 0; jj < ii; ++jj)
            {
                if (id == _plan.views[jj])
                {
                    return ValidationStatus::ViewCollision;
                }
            }
        }

        const Extent color = _plan.color;
        if (0 == color.width || 0 == color.height)
        {
            return ValidationStatus::Suspended;
        }
        if (color.width  != _plan.depth.width  || color.width  > limits.maxTextureSize
        ||  color.height != _plan.depth.height || color.height > limits.maxTextureSize)
        {
            return ValidationStatus::IncompatibleTarget;
        }

        // Single-sample first-frame pair. Live attachment validation follows
        // separately, before the host publishes replacement targets.
        constexpr uint32_t hdr = BGFX_CAPS_FORMAT_TEXTURE_2D | BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER;
        if (0 == limits.maxFBAttachments || hdr != (_caps->formats[_format] & hdr))
        {
            return ValidationStatus::UnsupportedColor;
        }
        if (0 == (_caps->formats[TextureFormat::D24S8] & BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER))
        {
            return ValidationStatus::UnsupportedDepth;
        }
        return _commit();
    }
}
