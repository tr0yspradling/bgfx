// Standalone CPU fixture. Link with the enabled pbr.cpp only.
#include "../m1/mock_device.h"
#include <limits>

namespace
{
    unsigned failures;
    void expect(const char* name, bool pass)
    {
        std::printf("%s\t%s\n", name, pass ? "pass" : "fail");
        failures += !pass;
    }
}

int main()
{
    using namespace bgfx;
    using namespace bgfx::pbr;
    using S = ValidationStatus;
    using Map = MaterialMap;
    Caps caps{};
    caps.rendererType = RendererType::Metal;
    caps.limits.maxViews = 32;
    caps.limits.maxTextures = 1024;
    caps.limits.maxFBAttachments = 8;
    caps.limits.maxTextureSize = 4096;
    caps.formats[TextureFormat::RGBA16F] = BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER | BGFX_CAPS_FORMAT_TEXTURE_2D;
    caps.formats[TextureFormat::D24S8] = BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER;
    caps.formats[TextureFormat::RGBA8] = BGFX_CAPS_FORMAT_TEXTURE_2D | BGFX_CAPS_FORMAT_TEXTURE_2D_SRGB;
    deviceCaps = &caps;
    Context* ctx = nullptr;
    expect("create context", create(ctx, &caps) == S::Ok && ctx);
    if (!ctx)
        return 1;

    auto same = [](auto a, auto b)
    {
        return a.slot == b.slot && a.generation == b.generation && a.epoch == b.epoch;
    };
    const Material defaults{};
    MaterialRef primary{};
    Material snapshot{};
    snapshot.metallic = 0;
    expect("create untextured", createMaterial(*ctx, defaults, primary) == S::Ok);
    expect("opaque white defaults", inspectMaterial(*ctx, primary, snapshot) == S::Ok
        && snapshot.baseColor[0] == 1 && snapshot.baseColor[1] == 1
        && snapshot.baseColor[2] == 1 && snapshot.baseColor[3] == 1
        && snapshot.metallic == 1 && snapshot.roughness == 1
        && same(snapshot.baseColorMap, TextureRef{}) && same(snapshot.metallicRoughnessMap, TextureRef{}));

    MaterialRef rejected = primary;
    struct BadFactor { const char* name; float value; };
    const BadFactor cases[] = {
        {"negative factors", -0.001f}, {"excess factors", 1.001f},
        {"NaN factors", std::numeric_limits<float>::quiet_NaN()},
        {"infinite factors", std::numeric_limits<float>::infinity()},
    };
    for (const auto& test : cases)
    {
        bool valid = true;
        for (unsigned i = 0; i < 6; ++i)
        {
            Material bad{};
            float* fields[] = {&bad.baseColor[0], &bad.baseColor[1], &bad.baseColor[2], &bad.baseColor[3],
                               &bad.metallic, &bad.roughness};
            *fields[i] = test.value;
            valid &= createMaterial(*ctx, bad, rejected) == S::InvalidResource && same(rejected, primary);
            valid &= updateMaterial(*ctx, primary, bad) == S::InvalidResource;
        }
        expect(test.name, valid);
    }

    TextureRef base{}, data{}, raw{}, pending{}, other{};
    constexpr Extent size{8, 4};
    expect("empty map", registerMaterialTexture(*ctx, {600}, {0, 4}, Map::BaseColor, other) == S::InvalidResource);
    expect("oversize map", registerMaterialTexture(*ctx, {600}, {8, 4097}, Map::BaseColor, other) == S::InvalidResource);
    expect("missing handle", registerMaterialTexture(*ctx, BGFX_INVALID_HANDLE, size, Map::BaseColor, other) == S::InvalidResource);
    expect("unknown map", registerMaterialTexture(*ctx, {600}, size, Map(99), other) == S::InvalidResource);
    expect("import base", registerMaterialTexture(*ctx, {600}, size, Map::BaseColor, base) == S::Ok);
    expect("duplicate handle", registerMaterialTexture(*ctx, {600}, size, Map::MetallicRoughness, other) == S::InvalidResource);
    expect("import data", registerMaterialTexture(*ctx, {601}, size, Map::MetallicRoughness, data) == S::Ok);
    expect("ordinary texture", registerTexture(*ctx, {602}, raw) == S::Ok);
    expect("reserve", reserveTexture(*ctx, pending) == S::Ok);
    Material change{};
    change.baseColorMap = raw;
    expect("untyped", updateMaterial(*ctx, primary, change) == S::InvalidResource);
    change.baseColorMap = pending;
    expect("pending", updateMaterial(*ctx, primary, change) == S::InvalidResource);
    change.baseColorMap = data;
    expect("linear as color", updateMaterial(*ctx, primary, change) == S::InvalidResource);
    change.baseColorMap = base;
    change.metallicRoughnessMap = base;
    expect("color as linear", createMaterial(*ctx, change, rejected) == S::InvalidResource);
    change.metallicRoughnessMap = {0, 0, 0};
    expect("malformed absent", updateMaterial(*ctx, primary, change) == S::StaleHandle);
    expect("unchanged after rejection", inspectMaterial(*ctx, primary, snapshot) == S::Ok
        && same(snapshot.baseColorMap, TextureRef{}) && same(snapshot.metallicRoughnessMap, TextureRef{}));

    change.metallicRoughnessMap = data;
    change.baseColor[1] = 0.25f;
    change.metallic = change.roughness = 0;
    expect("bind maps", updateMaterial(*ctx, primary, change) == S::Ok);
    MaterialRef shared{};
    expect("share maps", createMaterial(*ctx, change, shared) == S::Ok);
    change.baseColor[1] = 1;
    expect("destroy one user", destroyMaterial(*ctx, shared) == S::Ok);
    expect("double destroy", destroyMaterial(*ctx, shared) == S::StaleHandle);
    expect("still pinned", release(*ctx, base) == S::InvalidState && release(*ctx, data) == S::InvalidState);

    const ViewId views[] = {9, 4};
    const FramePlan plan{views, 2, size, size};
    FrameTargets active{};
    expect("prepare", prepareFrame(*ctx, plan, active) == S::Ok);
    expect("freeze create", createMaterial(*ctx, defaults, rejected) == S::InvalidState);
    expect("freeze update", updateMaterial(*ctx, primary, defaults) == S::InvalidState);
    expect("freeze destroy", destroyMaterial(*ctx, primary) == S::InvalidState);
    expect("freeze import", registerMaterialTexture(*ctx, {603}, size, Map::BaseColor, other) == S::InvalidState);
    const uint8_t pixel[] = {127, 31, 63, 255};
    auto upload = [&](uint32_t bytes)
    {
        return completeMaterialTexture(*ctx, pending, Map::MetallicRoughness, 1, 1, pixel, bytes);
    };
    expect("freeze upload", upload(4) == S::InvalidState);
    expect("freeze teardown", destroy(ctx) == S::InvalidState && ctx);
    if (!ctx)
        return 1;
    expect("frozen snapshot", inspectMaterial(*ctx, primary, snapshot) == S::Ok
        && same(snapshot.baseColorMap, base) && same(snapshot.metallicRoughnessMap, data)
        && snapshot.baseColor[1] == 0.25f && snapshot.metallic == 0 && snapshot.roughness == 0);
    expect("finish", finishFrame(*ctx) == S::Ok);
    expect("short upload", upload(3) == S::InvalidResource);
    fault = Fault::Upload;
    expect("upload allocation failure", upload(4) == S::AllocationFailed && !copies && !updates);
    fault = Fault::None;
    expect("retry upload", upload(4) == S::Ok && copies == 1 && updates == 1 && textures == 3);
    expect("repeat completion", upload(4) == S::InvalidState);
    change.metallicRoughnessMap = pending;
    expect("replace map", updateMaterial(*ctx, primary, change) == S::Ok);
    expect("old map released", release(*ctx, data) == S::Ok);
    expect("same slot new map", registerMaterialTexture(*ctx, {601}, size, Map::MetallicRoughness, other) == S::Ok
        && other.slot == data.slot && other.generation != data.generation);
    change.metallicRoughnessMap = data;
    expect("stale replacement", updateMaterial(*ctx, primary, change) == S::StaleHandle);
    expect("old pins preserved", release(*ctx, pending) == S::InvalidState && release(*ctx, base) == S::InvalidState);
    expect("next frame snapshot", prepareFrame(*ctx, plan, active) == S::Ok
        && inspectMaterial(*ctx, primary, snapshot) == S::Ok && same(snapshot.metallicRoughnessMap, pending)
        && snapshot.baseColor[1] == 1 && finishFrame(*ctx) == S::Ok);
    expect("unbind", updateMaterial(*ctx, primary, defaults) == S::Ok);
    expect("retire upload", release(*ctx, pending) == S::Ok && textures == 2);
    expect("late upload", upload(4) == S::StaleHandle);
    expect("retire borrowed", release(*ctx, base) == S::Ok && textures == 2);
    TextureRef srgb{};
    expect("reserve sRGB", reserveTexture(*ctx, srgb) == S::Ok);
    expectedUploadFlags = BGFX_TEXTURE_SRGB;
    expect("sRGB upload", completeMaterialTexture(*ctx, srgb, Map::BaseColor, 1, 1, pixel, 4) == S::Ok
        && copies == 2 && updates == 2 && textures == 3);
    expectedUploadFlags = BGFX_TEXTURE_NONE;
    Material colorOnly{};
    colorOnly.baseColorMap = srgb;
    expect("owned base", updateMaterial(*ctx, primary, colorOnly) == S::Ok);
    expect("destroy primary", destroyMaterial(*ctx, primary) == S::Ok);
    expect("release after destroy", release(*ctx, srgb) == S::Ok && textures == 2);

    MaterialRef pool[256]{};
    bool filled = true;
    for (auto& id : pool)
        filled &= createMaterial(*ctx, defaults, id) == S::Ok;
    expect("256 materials", filled);
    rejected = pool[0];
    Material overflow{};
    overflow.metallicRoughnessMap = other;
    expect("capacity rollback", createMaterial(*ctx, overflow, rejected) == S::AllocationFailed
        && same(rejected, pool[0]) && release(*ctx, other) == S::Ok);
    expect("stale inspect", inspectMaterial(*ctx, primary, snapshot) == S::StaleHandle);
    expect("stale update", updateMaterial(*ctx, primary, defaults) == S::StaleHandle);
    expect("stale destroy", destroyMaterial(*ctx, primary) == S::StaleHandle);
    expect("teardown full pool", destroy(ctx) == S::Ok && !ctx && !textures && !framebuffers);

    expect("new context", create(ctx, &caps) == S::Ok && ctx);
    if (!ctx)
        return 1;
    MaterialRef fresh{};
    TextureRef freshBase{};
    expect("new base", registerMaterialTexture(*ctx, {600}, size, Map::BaseColor, freshBase) == S::Ok);
    expect("new material", createMaterial(*ctx, defaults, fresh) == S::Ok);
    expect("foreign material", fresh.slot == primary.slot && fresh.generation == primary.generation
        && fresh.epoch != primary.epoch && inspectMaterial(*ctx, primary, snapshot) == S::StaleHandle);
    change.metallicRoughnessMap = {};
    expect("foreign map", updateMaterial(*ctx, fresh, change) == S::StaleHandle);
    change.baseColorMap = freshBase;
    expect("pending teardown upload", reserveTexture(*ctx, pending) == S::Ok && upload(4) == S::Ok);
    change.metallicRoughnessMap = pending;
    expect("pin for teardown", updateMaterial(*ctx, fresh, change) == S::Ok);
    deviceCaps = nullptr;
    expect("loss during inspect", inspectMaterial(*ctx, fresh, snapshot) == S::DeviceLost);
    deviceCaps = &caps;
    expect("loss latched update", updateMaterial(*ctx, fresh, defaults) == S::DeviceLost);
    expect("loss latched destroy", destroyMaterial(*ctx, fresh) == S::DeviceLost);
    expect("loss latched create", createMaterial(*ctx, defaults, rejected) == S::DeviceLost);
    expect("loss latched import", registerMaterialTexture(*ctx, {604}, size, Map::BaseColor, other) == S::DeviceLost);
    expect("loss latched upload", upload(4) == S::DeviceLost);
    expect("teardown pinned", destroy(ctx) == S::Ok && !ctx && !textures && !framebuffers && !commands);
    return failures ? 1 : 0;
}
