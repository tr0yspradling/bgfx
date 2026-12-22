#if defined(BGFX_CONFIG_PBR) && BGFX_CONFIG_PBR && !(defined(BGFX_SHARED_LIB_BUILD) && BGFX_SHARED_LIB_BUILD)

#if !defined(BGFX_PBR_MOCK_DEVICE)
#   include "pbr/bindings.inl"
#endif
#include "pbr/context.inl"
#include "pbr/materials.inl"
#include "pbr/lighting.inl"
#include "pbr/environment.inl"
#include "pbr/assets.inl"

#if defined(BGFX_PBR_BUILD_ID) != defined(BGFX_PBR_FORK_COMMIT)
#   error "Provide both the PBR package build ID and fork commit"
#endif

namespace bgfx::pbr
{
    const BuildInfo& getBuildInfo() noexcept
    {
        static constexpr BuildInfo info = {
            1, sizeof(BuildInfo),
#if defined(BGFX_PBR_BUILD_ID)
            BGFX_PBR_BUILD_ID, BGFX_PBR_FORK_COMMIT,
#else
            "", "", // Local builds without a package must not claim its identity.
#endif
            kInterfaceRevision, BGFX_API_VERSION, 14, // PBR interface, bgfx API, shader binary
            1, 1,                    // Environment and prepared scene schemas
        };
        return info;
    }

    ValidationStatus validateFrame(const Caps* _caps, const FramePlan& _plan)
    {
        return detail::prepareChecked(_caps, _plan, [] { return ValidationStatus::Ok; });
    }
}

#endif
