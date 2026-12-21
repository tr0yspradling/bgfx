// CPU contract for the first mixed frame. No device, renderer or window.
#include <pbr/contract.inl>
#include <cstdio>

#if !defined(BGFX_CONFIG_PBR) || (BGFX_CONFIG_PBR != 0 && BGFX_CONFIG_PBR != 1)
# error "Build the contract test with BGFX_CONFIG_PBR=0 or 1"
#endif

namespace
{
    namespace contract = bgfx::pbr::detail;
    using Status = bgfx::pbr::ValidationStatus;

    const char* name(Status _status)
    {
        switch (_status)
        {
        case Status::Ok:                   return "Ok";
        case Status::Disabled:             return "Disabled";
        case Status::DeviceNotInitialized: return "DeviceNotInitialized";
        case Status::DuplicateContext:     return "DuplicateContext";
        case Status::UnsupportedRenderer:  return "UnsupportedRenderer";
        case Status::InvalidViewCount:     return "InvalidViewCount";
        case Status::ViewOutOfRange:       return "ViewOutOfRange";
        case Status::ViewCollision:        return "ViewCollision";
        case Status::Suspended:            return "Suspended";
        case Status::IncompatibleTarget:   return "IncompatibleTarget";
        case Status::UnsupportedColor:     return "UnsupportedColor";
        case Status::UnsupportedDepth:     return "UnsupportedDepth";
        case Status::InvalidState:         return "InvalidState";
        case Status::StaleHandle:          return "StaleHandle";
        case Status::InvalidResource:      return "InvalidResource";
        case Status::MissingVariant:       return "MissingVariant";
        case Status::AllocationFailed:     return "AllocationFailed";
        case Status::DeviceLost:           return "DeviceLost";
        }
        return "Unknown";
    }

    struct Effects
    {
        unsigned draws = 0;
        unsigned allocations = 0;
        unsigned viewMutations = 0;

        bool operator==(const Effects&) const = default;
    };

    int failures = 0;

    void check(const char* _case, Status _expected, Status _actual, Effects _effects,
               Effects _allowed = {}, bool _stateValid = true)
    {
        const bool pass = _actual == _expected && _effects == _allowed && _stateValid;
        std::printf("{\"case\":\"%s\",\"expected\":\"%s\",\"actual\":\"%s\","
                    "\"draws\":%u,\"allocations\":%u,\"view_mutations\":%u,"
                    "\"state_valid\":%s,\"pass\":%s}\n",
                    _case, name(_expected), name(_actual), _effects.draws,
                    _effects.allocations, _effects.viewMutations,
                    _stateValid ? "true" : "false", pass ? "true" : "false");
        failures += !pass;
    }

    bgfx::Caps supported()
    {
        bgfx::Caps caps{};
        caps.rendererType = bgfx::RendererType::Metal;
        caps.limits.maxViews = 4;
        caps.limits.maxTextureSize = 4096;
        caps.limits.maxFBAttachments = 1;
        caps.formats[bgfx::TextureFormat::RGBA16F] =
            BGFX_CAPS_FORMAT_TEXTURE_2D | BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER;
        caps.formats[bgfx::TextureFormat::D24S8] = BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER;
        return caps;
    }

    void creation()
    {
        bgfx::Caps caps = supported();
        auto attempt = [](const char* _case, const bgfx::Caps* _caps, Status _expected, unsigned& slot)
        {
            const unsigned before = slot;
            Effects effects;
            const Status actual = contract::createChecked(_caps, slot != 0, [&]()
            {
                ++effects.allocations;
                ++slot;
                return Status::Ok;
            });
            const unsigned created = _expected == Status::Ok ? 1 : 0;
            check(_case, _expected, actual, effects, {0, created, 0}, slot == before + created);
        };

        unsigned slot = 0;
#if BGFX_CONFIG_PBR
        attempt("first-create", &caps, Status::Ok, slot);
        attempt("same-context-twice", &caps, Status::DuplicateContext, slot);
        unsigned other = 0;
        attempt("create-before-init", nullptr, Status::DeviceNotInitialized, other);
        caps.rendererType = bgfx::RendererType::Noop;
        unsigned noop = 0;
        attempt("create-noop", &caps, Status::UnsupportedRenderer, noop);
#else
        attempt("disabled-create", &caps, Status::Disabled, slot);
        unsigned other = 0;
        attempt("disabled-before-init", nullptr, Status::Disabled, other);
#endif
    }

    void frames()
    {
        // IDs follow the host's execution order, including the ordinary draw.
        const bgfx::ViewId views[] = {3, 0, 2, 1};
        const bgfx::pbr::FramePlan valid{views, 4, {2560, 1440}, {2560, 1440}};
        const bgfx::Caps caps = supported();
        auto attempt = [](const char* _case, const bgfx::Caps* _caps,
                          const bgfx::pbr::FramePlan& _plan, Status _expected)
        {
            Effects effects;
            const Status actual = contract::prepareChecked(_caps, _plan, [&]()
            {
                // Record entry into the effectful path, including transient attempts.
                ++effects.allocations;
                ++effects.viewMutations;
                ++effects.draws;
                return Status::Ok;
            });
            check(_case, _expected, actual, effects,
                  _expected == Status::Ok ? Effects{1, 1, 1} : Effects{});
        };

#if BGFX_CONFIG_PBR
        attempt("prepare-before-init", nullptr, valid, Status::DeviceNotInitialized);
        attempt("full-capacity-host-order", &caps, valid, Status::Ok);
        auto plan = valid;
        plan.views = nullptr;
        attempt("missing-layout", &caps, plan, Status::InvalidViewCount);
        plan = valid;
        plan.count = 0;
        attempt("empty-layout", &caps, plan, Status::InvalidViewCount);
        auto limited = caps;
        limited.limits.maxViews = 3;
        attempt("insufficient-capacity", &limited, valid, Status::InvalidViewCount);
        const bgfx::ViewId collision[] = {3, 0, 2, 0};
        plan = valid;
        plan.views = collision;
        attempt("late-host-collision", &caps, plan, Status::ViewCollision);
        const bgfx::ViewId outside[] = {3, 0, 2, 4};
        plan.views = outside;
        attempt("id-equals-limit", &caps, plan, Status::ViewOutOfRange);
        const bgfx::ViewId high[] = {0, 1, 2, UINT16_MAX};
        plan.views = high;
        attempt("id-above-limit", &caps, plan, Status::ViewOutOfRange);

        plan = valid;
        plan.color.width = 0;
        attempt("zero-width", &caps, plan, Status::Suspended);
        plan = valid;
        plan.color.height = 0;
        attempt("zero-height", &caps, plan, Status::Suspended);
        plan = valid;
        plan.depth.width = 1280;
        attempt("depth-width-mismatch", &caps, plan, Status::IncompatibleTarget);
        plan = valid;
        plan.depth.height = 720;
        attempt("depth-height-mismatch", &caps, plan, Status::IncompatibleTarget);
        limited = caps;
        limited.limits.maxTextureSize = 2048;
        attempt("texture-too-large", &limited, valid, Status::IncompatibleTarget);
        limited = caps;
        plan = valid;
        plan.color.height = plan.depth.height = 4097;
        attempt("height-above-limit", &caps, plan, Status::IncompatibleTarget);
        plan.color.height = plan.depth.height = 4096;
        const bgfx::ViewId wide[] = {4095, 255, 0, 17};
        plan.views = wide;
        limited.limits.maxViews = 4096;
        attempt("wide-ids-at-limit", &limited, plan, Status::Ok);
        limited = caps;
        limited.rendererType = bgfx::RendererType::Count;
        attempt("unresolved-renderer", &limited, valid, Status::UnsupportedRenderer);
        limited.rendererType = bgfx::RendererType::Noop;
        attempt("renderer-lost", &limited, valid, Status::UnsupportedRenderer);
        limited = caps;
        limited.limits.maxFBAttachments = 0;
        attempt("no-color-slot", &limited, valid, Status::UnsupportedColor);
        limited = caps;
        limited.formats[bgfx::TextureFormat::RGBA16F] = BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER;
        attempt("hdr-not-sampleable", &limited, valid, Status::UnsupportedColor);
        limited.formats[bgfx::TextureFormat::RGBA16F] = BGFX_CAPS_FORMAT_TEXTURE_2D;
        attempt("hdr-not-renderable", &limited, valid, Status::UnsupportedColor);
        limited = caps;
        limited.formats[bgfx::TextureFormat::D24S8] = BGFX_CAPS_FORMAT_TEXTURE_2D;
        attempt("depth-not-renderable", &limited, valid, Status::UnsupportedDepth);
        attempt("valid-after-rejections", &caps, valid, Status::Ok);
#else
        attempt("disabled-frame", &caps, valid, Status::Disabled);
#endif
    }
}

int main()
{
    creation();
    frames();
    return failures == 0 ? 0 : 1;
}
