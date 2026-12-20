#pragma once

#include <bgfx/bgfx.h>

namespace bgfx::pbr::detail
{
    enum class Status
    {
        Ok,
        Disabled,
        DeviceNotInitialized,
        DuplicateContext,
        UnsupportedRenderer,
        InvalidViewCount,
        ViewOutOfRange,
        ViewCollision,
        Suspended,
        IncompatibleTarget,
        UnsupportedColor,
        UnsupportedDepth,
    };

    struct Extent
    {
        uint32_t width;
        uint32_t height;
    };

    struct FramePlan
    {
        const ViewId* views;
        uint16_t count;
        Extent color;
        Extent depth;
    };

    // Supply a snapshot only for a live device. Never call getCaps() to test
    // initialization. A live Noop backend and a missing device are distinct.
    inline Status checkDevice(const Caps* _caps)
    {
#if !defined(BGFX_CONFIG_PBR) || !BGFX_CONFIG_PBR
        (void)_caps;
        return Status::Disabled;
#else
        if (nullptr == _caps)
        {
            return Status::DeviceNotInitialized;
        }
        if (RendererType::Noop == _caps->rendererType || RendererType::Count == _caps->rendererType)
        {
            return Status::UnsupportedRenderer;
        }
        return Status::Ok;
#endif
    }

    // Keep publication, resource operations and command recording behind
    // the commit boundary. Neither preflight owns any persistent state.
    template<typename Commit>
    [[nodiscard]] Status createChecked(const Caps* _caps, bool _registered, Commit&& _commit)
    {
        const Status status = checkDevice(_caps);
        if (Status::Ok != status)
        {
            return status;
        }
        if (_registered)
        {
            return Status::DuplicateContext;
        }
        return _commit();
    }

    template<typename Commit>
    [[nodiscard]] Status prepareChecked(const Caps* _caps, const FramePlan& _plan, Commit&& _commit)
    {
        const Status status = checkDevice(_caps);
        if (Status::Ok != status)
        {
            return status;
        }

        const Caps::Limits& limits = _caps->limits;
        if (nullptr == _plan.views || 0 == _plan.count || _plan.count > limits.maxViews)
        {
            return Status::InvalidViewCount;
        }

        // Small mixed-frame layout in host execution order. Never sort or remap.
        for (uint16_t ii = 0; ii < _plan.count; ++ii)
        {
            const ViewId id = _plan.views[ii];
            if (id >= limits.maxViews)
            {
                return Status::ViewOutOfRange;
            }
            for (uint16_t jj = 0; jj < ii; ++jj)
            {
                if (id == _plan.views[jj])
                {
                    return Status::ViewCollision;
                }
            }
        }

        const Extent color = _plan.color;
        if (0 == color.width || 0 == color.height)
        {
            return Status::Suspended;
        }
        if (color.width  != _plan.depth.width  || color.width  > limits.maxTextureSize
        ||  color.height != _plan.depth.height || color.height > limits.maxTextureSize)
        {
            return Status::IncompatibleTarget;
        }

        // Single-sample first-frame pair. Live attachment validation follows
        // separately, before the host publishes replacement targets.
        constexpr uint32_t hdr = BGFX_CAPS_FORMAT_TEXTURE_2D | BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER;
        if (0 == limits.maxFBAttachments || hdr != (_caps->formats[TextureFormat::RGBA16F] & hdr))
        {
            return Status::UnsupportedColor;
        }
        if (0 == (_caps->formats[TextureFormat::D24S8] & BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER))
        {
            return Status::UnsupportedDepth;
        }
        return _commit();
    }
}
