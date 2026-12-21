// Public includes only. The probe never initializes a device.
// A host header can define Status before the public PBR include.
#define Status int
#include <bgfx/pbr.h>
#ifndef Status
# error "The PBR header must preserve the host's Status macro"
#endif
#undef Status

#include <bgfx/bgfx.h>
#include <bgfx/c99/bgfx.h>

#if !defined(TEST_PBR) || (TEST_PBR != 0 && TEST_PBR != 1)
# error "Select the expected library configuration with TEST_PBR"
#endif

int main()
{
    // Exercise the ordinary API in both configurations so the link map
    // always includes the core object, even with lazy archive extraction.
    if (!bgfx_get_interface(BGFX_API_VERSION)
    ||  bgfx_get_interface(BGFX_API_VERSION - 1)
    ||  bgfx_get_interface(BGFX_API_VERSION + 1))
    {
        return 1;
    }

#if TEST_PBR
    using namespace bgfx::pbr;
    const bgfx::ViewId ids[] = { 3, 0, 1 };
    const FramePlan plan{ids, 3, {640, 360}, {640, 360}};
    bgfx::Caps caps{};
    caps.rendererType = bgfx::RendererType::Metal;
    caps.limits.maxViews = 4;
    caps.limits.maxTextureSize = 1024;
    caps.limits.maxFBAttachments = 1;
    caps.formats[bgfx::TextureFormat::RGBA16F] =
        BGFX_CAPS_FORMAT_TEXTURE_2D | BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER;
    caps.formats[bgfx::TextureFormat::D24S8] = BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER;
    if (validateFrame(nullptr, plan) != ValidationStatus::DeviceNotInitialized
    ||  validateFrame(&caps, plan) != ValidationStatus::Ok)
    {
        return 2;
    }
    caps.limits.maxViews = 3;
    if (validateFrame(&caps, plan) != ValidationStatus::ViewOutOfRange)
    {
        return 3;
    }
#endif
    return 0;
}
