// CPU-only. Link with enabled src/pbr.cpp, without a renderer.
#include "../m1/mock_device.h"

int main()
{
    using namespace bgfx;
    using namespace bgfx::pbr;
    using S = ValidationStatus;
    constexpr auto sample = BGFX_CAPS_FORMAT_TEXTURE_2D;
    constexpr auto render = BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER;
    Caps caps{};
    caps.rendererType = RendererType::Metal;
    caps.limits.maxViews = 16;
    caps.limits.maxTextures = 1024;
    caps.limits.maxFBAttachments = 8;
    caps.limits.maxTextureSize = 4096;
    caps.formats[TextureFormat::D24S8] = render;
    caps.formats[TextureFormat::RGBA16F] = sample | render;
    deviceCaps = &caps;
    Context* ctx = nullptr;
    const ViewId views[] = {9, 4};
    constexpr uint64_t pixels = 256 * 128;
    const FramePlan plan{views, 2, {256, 128}, {256, 128}};
    FrameTargets half{}, full{}, out{};
    for (auto missing : {sample, render})
    {
        caps.formats[TextureFormat::RGBA32F] = (sample | render) & ~missing;
        CHECK(create(ctx, &caps) == S::Ok);
        CHECK(validateFrame(&caps, plan) == S::Ok);
        CHECK(prepareFloatFrame(*ctx, plan, out) == S::UnsupportedColor && !attempts);
        CHECK(destroy(ctx) == S::Ok);
    }

    caps.formats[TextureFormat::RGBA32F] = sample | render;
    caps.formats[TextureFormat::RGBA16F] = 0;
    CHECK(create(ctx, &caps) == S::Ok);
    CHECK(validateFrame(&caps, plan) == S::UnsupportedColor);
    CHECK(prepareFrame(*ctx, plan, out) == S::UnsupportedColor);
    CHECK(prepareFloatFrame(*ctx, {views, 2, {}, {}}, out) == S::Suspended && !attempts);
    CHECK(prepareFloatFrame(*ctx, plan, full) == S::Ok);
    CHECK(observedFormat[full.color.idx] == TextureFormat::RGBA32F);
    CHECK(observedFormat[full.depth.idx] == TextureFormat::D24S8);
    CHECK(prepareFloatFrame(*ctx, plan, out) == S::InvalidState);
    CHECK(finishFrame(*ctx) == S::Ok && destroy(ctx) == S::Ok);

    caps.formats[TextureFormat::RGBA16F] = sample | render;
    CHECK(create(ctx, &caps) == S::Ok);
    CHECK(prepareFrame(*ctx, plan, half, pixels * 12) == S::Ok);
    CHECK(finishFrame(*ctx) == S::Ok);
    const unsigned before = attempts;
    CHECK(prepareFloatFrame(*ctx, plan, out, pixels * 16 - 1) == S::AllocationFailed);
    CHECK(attempts == before);
    CHECK(prepareFloatFrame(*ctx, plan, out, pixels * 20 - 1) == S::AllocationFailed);
    CHECK(attempts == before + 1 && !out.generation);
    fault = Fault::FloatColor;
    CHECK(prepareFloatFrame(*ctx, plan, out) == S::AllocationFailed);
    CHECK(!out.generation && textures == 2 && framebuffers == 1);
    CHECK(validateTargets(*ctx, half) == S::Ok);
    fault = Fault::Framebuffer;
    CHECK(prepareFloatFrame(*ctx, plan, out) == S::AllocationFailed);
    CHECK(!out.generation && textures == 2 && framebuffers == 1);
    CHECK(validateTargets(*ctx, half) == S::Ok);
    CHECK(prepareFrame(*ctx, plan, out, 0) == S::Ok && out.generation == half.generation);
    CHECK(finishFrame(*ctx) == S::Ok);
    fault = Fault::None;
    CHECK(prepareFloatFrame(*ctx, plan, full, pixels * 20) == S::Ok);
    CHECK(observedFormat[full.color.idx] == TextureFormat::RGBA32F);
    CHECK(full.generation == half.generation + 1 && validateTargets(*ctx, half) == S::StaleHandle);
    CHECK(finishFrame(*ctx) == S::Ok);
    CHECK(prepareFloatFrame(*ctx, plan, out, 0) == S::Ok && out.generation == full.generation);
    CHECK(finishFrame(*ctx) == S::Ok);
    CHECK(prepareFrame(*ctx, plan, out, 0) == S::AllocationFailed);
    CHECK(validateTargets(*ctx, full) == S::Ok);
    CHECK(prepareFrame(*ctx, plan, half) == S::Ok && validateTargets(*ctx, full) == S::StaleHandle);
    CHECK(observedFormat[half.color.idx] == TextureFormat::RGBA16F);
    CHECK(finishFrame(*ctx) == S::Ok);

    BorrowedTargets borrowed{{500}, {501}, plan.color, TextureFormat::RGBA32F, TextureFormat::D24S8, 1};
    CHECK(prepareBorrowedFrame(*ctx, plan, borrowed, out) == S::IncompatibleTarget);
    borrowed.colorFormat = TextureFormat::RGBA16F;
    CHECK(prepareBorrowedFrame(*ctx, plan, borrowed, out) == S::Ok && !textures);
    CHECK(finishFrame(*ctx) == S::Ok);
    CHECK(prepareFloatFrame(*ctx, plan, full) == S::Ok && validateTargets(*ctx, out) == S::StaleHandle);
    CHECK(finishFrame(*ctx) == S::Ok);
    CHECK(prepareBorrowedFrame(*ctx, plan, borrowed, out) == S::Ok && !textures);
    CHECK(validateTargets(*ctx, full) == S::StaleHandle);
    CHECK(finishFrame(*ctx) == S::Ok && destroy(ctx) == S::Ok);
    CHECK(!textures && !framebuffers && !commands);
    std::puts("float target lifecycle passed");
}
