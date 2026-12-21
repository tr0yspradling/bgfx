#include "mock_device.h"

int main()
{
    using namespace bgfx;
    using namespace bgfx::pbr;
    using S = ValidationStatus;
    Caps caps{};
    caps.rendererType = RendererType::Metal;
    caps.limits.maxViews = 32;
    caps.limits.maxTextures = 1024;
    caps.limits.maxFBAttachments = 8;
    caps.limits.maxTextureSize = 4096;
    caps.formats[TextureFormat::RGBA16F] = BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER | BGFX_CAPS_FORMAT_TEXTURE_2D;
    caps.formats[TextureFormat::D24S8] = BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER;
    caps.formats[TextureFormat::RGBA8] = BGFX_CAPS_FORMAT_TEXTURE_2D;
    deviceCaps = &caps;
    Context* ctx = nullptr;
    CHECK(create(ctx, nullptr) == S::DeviceNotInitialized && !ctx);
    CHECK(create(ctx, &caps) == S::Ok);
    CHECK(create(ctx, &caps) == S::DuplicateContext);
    CHECK(finishFrame(*ctx) == S::InvalidState);
    ViewId views[] = {9, 4};
    FramePlan plan{views, 2, {2560, 1440}, {2560, 1440}};
    FrameTargets active{};
    CHECK(validateTargets(*ctx, active) == S::StaleHandle);
    auto badIndex = plan;
    badIndex.sceneIndex = plan.count;
    CHECK(validateFrame(&caps, badIndex) == S::ViewOutOfRange);
    CHECK(prepareFrame(*ctx, badIndex, active) == S::ViewOutOfRange && !attempts);
    CHECK(prepareFrame(*ctx, plan, active) == S::Ok);
    CHECK(prepareFrame(*ctx, plan, active) == S::InvalidState);
    CHECK(validateTargets(*ctx, active) == S::Ok && active.epoch != 0 && active.generation == 1);
    auto wrong = active;
    ++wrong.color.idx;
    CHECK(validateTargets(*ctx, wrong) == S::StaleHandle);
    wrong = active;
    ++wrong.size.height;
    CHECK(validateTargets(*ctx, wrong) == S::StaleHandle);
    CHECK(destroy(ctx) == S::InvalidState && ctx);
    CHECK(finishFrame(*ctx) == S::Ok);
    FramePlan replacement{views, 2, {3440, 1440}, {3440, 1440}};
    FrameTargets out{};
    CHECK(prepareFrame(*ctx, {views, 2, {}, {}}, out) == S::Suspended);
    CHECK(attempts == 2 && textures == 2 && framebuffers == 1);
    for (Fault failure : {Fault::Color, Fault::Depth, Fault::InvalidPair, Fault::Framebuffer, Fault::None})
    {
        fault = failure;
        const unsigned before = attempts;
        const auto budget = failure == Fault::None ? 3440u*1440*8 : UINT64_MAX;
        CHECK(prepareFrame(*ctx, replacement, out, budget) ==
              (failure == Fault::InvalidPair ? S::IncompatibleTarget : S::AllocationFailed));
        CHECK(attempts == before + ((failure == Fault::None || failure == Fault::Color) ? 1 : 2));
        CHECK(textures == 2 && framebuffers == 1 && live[active.color.idx]
              && live[active.depth.idx] && live[active.framebuffer.idx]);
        CHECK(prepareFrame(*ctx, plan, out, 0) == S::Ok);
        CHECK(validateTargets(*ctx, active) == S::Ok && out.generation == active.generation);
        CHECK(active.framebuffer.idx == out.framebuffer.idx && active.color.idx == out.color.idx
              && active.depth.idx == out.depth.idx);
        CHECK(finishFrame(*ctx) == S::Ok);
    }
    CHECK(prepareFrame(*ctx, replacement, out) == S::Ok);
    CHECK(!live[active.framebuffer.idx] && out.size.width == 3440);
    CHECK(validateTargets(*ctx, active) == S::StaleHandle);
    CHECK(validateTargets(*ctx, out) == S::Ok && out.generation == 2);
    auto recycled = out;
    recycled.generation = active.generation;
    CHECK(validateTargets(*ctx, recycled) == S::StaleHandle);
    CHECK(finishFrame(*ctx) == S::Ok);
    BorrowedTargets pair{{500}, {501}, plan.color, TextureFormat::RGBA16F, TextureFormat::D24S8, 2};
    CHECK(prepareBorrowedFrame(*ctx, plan, pair, out) == S::IncompatibleTarget);
    pair.samples = 1;
    pair.color = out.color;
    CHECK(prepareBorrowedFrame(*ctx, plan, pair, out) == S::InvalidResource);
    pair.color = {500};
    CHECK(prepareBorrowedFrame(*ctx, plan, pair, out) == S::Ok);
    CHECK(out.color.idx == 500 && out.depth.idx == 501 && !textures && framebuffers == 1);
    CHECK(finishFrame(*ctx) == S::Ok);

    const auto original = out.framebuffer;
    pair.depth = {502};
    fault = Fault::Framebuffer;
    CHECK(prepareBorrowedFrame(*ctx, plan, pair, out) == S::AllocationFailed);
    CHECK(live[original.idx] && out.depth.idx == 501 && framebuffers == 1);
    fault = Fault::None;
    CHECK(prepareBorrowedFrame(*ctx, plan, pair, out) == S::Ok);
    CHECK(!live[original.idx] && out.depth.idx == 502 && framebuffers == 1 && !textures);
    CHECK(finishFrame(*ctx) == S::Ok);
    pair.color = {503};
    CHECK(prepareBorrowedFrame(*ctx, plan, pair, out) == S::Ok);
    CHECK(out.color.idx == 503 && out.depth.idx == 502 && framebuffers == 1);
    CHECK(finishFrame(*ctx) == S::Ok);
    auto swapped = pair;
    swapped.color = pair.depth;
    swapped.depth = pair.color;
    CHECK(prepareBorrowedFrame(*ctx, plan, swapped, out) == S::InvalidResource);
    auto resized = pair;
    resized.size = replacement.color;
    resized.depth = {504};
    CHECK(prepareBorrowedFrame(*ctx, replacement, resized, out) == S::IncompatibleTarget);

    TextureRef canceled, imported, pending;
    CHECK(reserveTexture(*ctx, canceled) == S::Ok);
    CHECK(release(*ctx, canceled) == S::Ok);
    CHECK(release(*ctx, canceled) == S::StaleHandle);
    CHECK(reserveTexture(*ctx, pending) == S::Ok);
    CHECK(pending.slot == canceled.slot && pending.generation != canceled.generation);
    const uint8_t pixel[] = {127, 0, 0, 255};
    CHECK(completeTexture(*ctx, canceled, 1, 1, pixel, 4) == S::StaleHandle && copies == 0);
    CHECK(completeTexture(*ctx, pending, 1, 1, pixel, 3) == S::InvalidResource);
    CHECK(completeTexture(*ctx, pending, 1, 1, nullptr, 4) == S::InvalidResource);
    CHECK(registerTexture(*ctx, {600}, imported) == S::Ok);
    TextureRef duplicate{};
    CHECK(registerTexture(*ctx, {600}, duplicate) == S::InvalidResource && !duplicate.epoch);
    Context* other = nullptr;
    CHECK(create(other, &caps) == S::Ok);
    CHECK(validateTargets(*other, out) == S::StaleHandle);
    TextureRef foreign;
    CHECK(reserveTexture(*other, foreign) == S::Ok);
    CHECK(release(*other, imported) == S::StaleHandle);
    CHECK(completeTexture(*ctx, foreign, 1, 1, pixel, 4) == S::StaleHandle);
    CHECK(destroy(other) == S::Ok);

    auto alias = pair;
    alias.depth = {600};
    CHECK(prepareBorrowedFrame(*ctx, plan, alias, out) == S::InvalidResource);
    views[0] = 4;
    views[1] = 9;
    plan.sceneIndex = 1;
    CHECK(prepareBorrowedFrame(*ctx, plan, pair, out) == S::Ok);
    views[1] = 12; // Only the prepared snapshot may control submission.
    CHECK(release(*ctx, imported) == S::InvalidState);
    CHECK(completeTexture(*ctx, pending, 1, 1, pixel, 4) == S::InvalidState);
    Encoder encoder;
    uint8_t storage[80]{};
    TransientVertexBuffer vertices{storage, sizeof(storage), 0, 20, {1}, {2}};
    TexturedDraw draw{&vertices, 1, 3, {1}, {2}, foreign, BGFX_STATE_WRITE_RGB};
    CHECK(submitTextured(*ctx, encoder, draw) == S::StaleHandle);
    draw.texture = pending;
    CHECK(submitTextured(*ctx, encoder, draw) == S::InvalidResource);
    draw.texture = imported;
    draw.program = BGFX_INVALID_HANDLE;
    CHECK(submitTextured(*ctx, encoder, draw) == S::MissingVariant);
    draw.program = {1};
    draw.count = UINT32_MAX;
    CHECK(submitTextured(*ctx, encoder, draw) == S::InvalidResource && !commands);
    draw.count = 3;
    CHECK(submitTextured(*ctx, encoder, draw) == S::Ok && commands == 4);
    CHECK(finishFrame(*ctx) == S::Ok);
    CHECK(submitTextured(*ctx, encoder, draw) == S::InvalidState && commands == 4);
    fault = Fault::Upload;
    CHECK(completeTexture(*ctx, pending, 1, 1, pixel, 4) == S::AllocationFailed);
    CHECK(!copies && !updates);
    fault = Fault::None;
    CHECK(completeTexture(*ctx, pending, 1, 1, pixel, 4) == S::Ok && copies == 1 && updates == 1);
    CHECK(completeTexture(*ctx, pending, 1, 1, pixel, 4) == S::InvalidState);
    CHECK(release(*ctx, pending) == S::Ok && !textures);
    TextureRef slots[63];
    for (TextureRef& slot : slots)
        CHECK(reserveTexture(*ctx, slot) == S::Ok);
    CHECK(reserveTexture(*ctx, duplicate) == S::AllocationFailed);
    CHECK(completeTexture(*ctx, slots[0], 1, 1, pixel, 4) == S::Ok && textures == 1);
    CHECK(destroy(ctx) == S::Ok && !ctx && !textures && !framebuffers);
    CHECK(destroy(ctx) == S::InvalidState);
    CHECK(create(ctx, &caps) == S::Ok);
    CHECK(validateTargets(*ctx, out) == S::StaleHandle);
    CHECK(reserveTexture(*ctx, pending) == S::Ok && pending.epoch != canceled.epoch);
    CHECK(completeTexture(*ctx, canceled, 1, 1, pixel, 4) == S::StaleHandle);
    CHECK(destroy(ctx) == S::Ok);
    // A lost device cannot be revived by switching the reported type back.
    // Check both frame preparation and a device change between prepare and submit.
    for (int boundary = 0; boundary < 5; ++boundary)
    {
        CHECK(create(ctx, &caps) == S::Ok);
        CHECK(registerTexture(*ctx, {600}, imported) == S::Ok);
        CHECK(reserveTexture(*ctx, pending) == S::Ok);
        CHECK(prepareFrame(*ctx, plan, active) == S::Ok);
        if (boundary != 1 && boundary != 3)
            CHECK(finishFrame(*ctx) == S::Ok);
        Caps changed = caps;
        if (boundary == 4)
            ++changed.deviceId;
        else
            changed.rendererType = RendererType::Noop;
        deviceCaps = &changed;
        const unsigned recorded = commands, allocations = attempts;
        draw.texture = imported;
        switch (boundary)
        {
        case 0: CHECK(prepareFrame(*ctx, replacement, out) == S::DeviceLost); break;
        case 1: CHECK(submitTextured(*ctx, encoder, draw) == S::DeviceLost); break;
        case 2: CHECK(completeTexture(*ctx, pending, 1, 1, pixel, 4) == S::DeviceLost); break;
        case 3: CHECK(finishFrame(*ctx) == S::DeviceLost); break;
        case 4: CHECK(validateTargets(*ctx, active) == S::DeviceLost); break;
        }
        deviceCaps = &caps;
        CHECK(validateTargets(*ctx, active) == S::DeviceLost);
        CHECK(prepareFrame(*ctx, plan, out) == S::DeviceLost);
        CHECK(registerTexture(*ctx, {601}, duplicate) == S::DeviceLost);
        CHECK(reserveTexture(*ctx, duplicate) == S::DeviceLost);
        CHECK(release(*ctx, imported) == S::DeviceLost);
        CHECK(completeTexture(*ctx, pending, 1, 1, pixel, 4) == S::DeviceLost);
        CHECK(commands == recorded && attempts == allocations);
        CHECK(destroy(ctx) == S::Ok && !textures && !framebuffers);
    }
    Caps unrelated = caps;
    ++unrelated.vendorId;
    CHECK(create(ctx, &unrelated) == S::DeviceLost && !ctx);
    std::puts("context lifecycle passed");
}
