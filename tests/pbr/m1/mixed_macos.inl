// FRAME-02. One application, one default encoder. Only the host advances frames.
#if defined(M1_HDR)
#include "../common/readback.h"
#include "hdr_macos.inl"
#endif
namespace mixed
{
using bgfx::ViewId;
constexpr ViewId Scene = 20, Ordinary = 21, Present = 30, Overlay = 40, Corner = 50;
constexpr bgfx::FrameBufferHandle Back = BGFX_INVALID_HANDLE;
constexpr uint64_t Write = BGFX_STATE_WRITE_RGB | BGFX_STATE_WRITE_A;

struct Case
{
    const char* name;
    unsigned distance;
    ViewId order[5];
};

constexpr Case cases[] = {
    {"crossing-scene-first", 3, {Scene, Ordinary, Present, Overlay, Corner}},
    {"crossing-host-first",  3, {Ordinary, Scene, Present, Overlay, Corner}},
    {"behind-scene-first",   9, {Scene, Ordinary, Present, Overlay, Corner}},
    {"behind-host-first",    9, {Ordinary, Scene, Present, Overlay, Corner}},
};

// The inline Metal renderer exposes the preceding frame on the next swap.
// Capture the executed order separately from our command log.
static void readProfile(Report previous)
{
    if (!previous)
        return;
    const auto& stats = *bgfx::getStats();
    NSMutableArray* profile = [NSMutableArray array];
    for (unsigned i = 0; i < stats.numViewStats; ++i)
    {
        const auto& view = stats.viewStats[i];
        [profile addObject:@[@(view.view), @(view.type), @(view.numCalls)]];
    }
#if defined(M1_HDR)
    previous[@"read"][@"blits"] = @(stats.numBlit);
#endif
    previous[@"submissions"] = @(stats.numDraw);
    previous[@"profile"] = profile;
}

struct View
{
    ViewId id;
    bgfx::FrameBufferHandle fb;
    uint16_t clear;

    void configure(uint16_t width, uint16_t height, int16_t x = 0, int16_t y = 0) const
    {
        bgfx::setViewMode(id, bgfx::ViewMode::Sequential);
        bgfx::setViewFrameBuffer(id, fb);
        bgfx::setViewRect(id, x, y, width, height);
        bgfx::setViewClear(id, clear, 0x000000ff, 1.0f);
        bgfx::setViewTransform(id, nullptr, nullptr);
    }
};

// This unrelated host viewport is configured once, before all mixed frames.
constexpr View corner{Corner, Back, BGFX_CLEAR_NONE};

static bool record(const Case& test, const ShaderDraw& scene, bgfx::TextureHandle green, Report draw)
{
    const auto& target = scene.target;
    const auto& caps = *bgfx::getCaps();
    auto vertices = orientation::mesh(float(target.width)/target.height, false, caps);
    const uint32_t screen = uint32_t(vertices.size()) - 3;
    // The conventional object faces the opposite way from T07. It is
    // parallel to the image plane and keeps its angular size at both depths.
    auto rectangle = [&](int left, int top, int right, int bottom, float z) {
        auto add = [&](int x, int y) {
            vertices.push_back({2.0f*x/target.width, 1-2.0f*y/target.height, z,
                                0.5f/180, 120.5f/121}); // White texel in the T07 atlas.
        };
        add(left, top); add(left, bottom); add(right, top);
        add(right, top); add(left, bottom); add(right, bottom);
    };
    rectangle(90, 750, 1120, 795, orientation::depth(test.distance, caps.homogeneousDepth));
    // Opaque display-white cross. No blending or second display conversion.
    rectangle(528, 766, 616, 778, 0.5f);
    rectangle(566, 728, 578, 816, 0.5f);
    const uint32_t count = uint32_t(vertices.size());
    bgfx::VertexLayout layout;
    layout.begin().add(bgfx::Attrib::Position, 3, bgfx::AttribType::Float)
                  .add(bgfx::Attrib::TexCoord0, 2, bgfx::AttribType::Float).end();
    if (layout.getStride() != sizeof(orientation::Vertex)
        || bgfx::getAvailTransientVertexBuffer(count, layout) < count)
        return false;
    bgfx::TransientVertexBuffer buffer;
    bgfx::allocTransientVertexBuffer(&buffer, count, layout);
    std::memcpy(buffer.data, vertices.data(), count * sizeof(orientation::Vertex));

    // Restrict the permutation to the adjacent pair owned by the application.
    bgfx::setViewOrder(Scene, 2, test.order);
    const View first{test.order[0], target.fb, BGFX_CLEAR_COLOR | BGFX_CLEAR_DEPTH};
    const View second{test.order[1], target.fb, BGFX_CLEAR_NONE};
    const View display{Present, Back, BGFX_CLEAR_NONE}, ui{Overlay, Back, BGFX_CLEAR_NONE};
    for (const View& view : {first, second, display, ui})
        view.configure(target.width, target.height);

    NSMutableArray* commands = [NSMutableArray array];
    draw[@"commands"] = commands;
    auto submit = [&](const View& view, uint32_t start, uint32_t n, uint64_t state,
                      bgfx::TextureHandle texture) {
        const bool hdr = view.id == Present;
        const auto program = hdr ? scene.present : scene.texture;
        const bool scissor = view.id == first.id;
        if (scissor)
        {
            // A retained scissor would cut off either the strip's free end
            // or most of the labeled object. The next draw relies on discard.
            if (view.id == Scene)
                bgfx::setScissor(target.width/2 - 1100, 0, 2200, target.height);
            else
                bgfx::setScissor(target.width/2 + 90, 750, 1030, 45);
        }
        bgfx::setVertexBuffer(0, &buffer, start, n);
        bgfx::setTexture(0, hdr ? scene.hdrInput : scene.input, texture,
                         BGFX_SAMPLER_POINT | BGFX_SAMPLER_U_CLAMP | BGFX_SAMPLER_V_CLAMP);
        bgfx::setState(state);
        constexpr uint8_t discard = BGFX_DISCARD_ALL;
        bgfx::submit(view.id, program, 0, discard);
        [commands addObject:@{@"view": @(view.id), @"fb": @(view.fb.idx), @"clear": @(view.clear),
            @"vertices": @(n), @"texture": @(texture.idx), @"program": @(program.idx),
            @"state": @(state), @"scissor": @(scissor), @"discard": @(discard)}];
    };
    // Submit the corner first. Only the host's view order puts it on top.
    submit(corner, screen, 3, Write, green);
    for (const View& view : {first, second})
    {
        if (view.id == Scene)
            submit(view, 0, screen, Write | BGFX_STATE_WRITE_Z | BGFX_STATE_DEPTH_TEST_LEQUAL
                   | BGFX_STATE_CULL_CCW, scene.ramp);
        else
            submit(view, screen+3, 6, Write | BGFX_STATE_WRITE_Z | BGFX_STATE_DEPTH_TEST_LESS, green);
    }
    submit(display, screen, 3, Write, target.color);
    submit(ui, screen+9, 12, Write, scene.ramp);
    return true;
}

static bool run(ShaderDraw& scene, Report row, const ShaderPack& pack, Callbacks& callbacks,
                CAMetalLayer* layer, NSString* name, uint64_t expected)
{
    for (const Case& test : cases)
        if (bgfx::pbr::validateFrame(bgfx::getCaps(), {test.order, 5, scene.size, scene.size})
            != bgfx::pbr::ValidationStatus::Ok)
            return false;
    if (!bgfx::isTextureValid(0, false, 1, Format::RGBA8, BGFX_TEXTURE_NONE))
        return false;
    constexpr orientation::Pixel pixel{0, 255, 0};
    const auto green = bgfx::createTexture2D(1, 1, false, 1, Format::RGBA8, BGFX_TEXTURE_NONE,
                                             bgfx::copy(&pixel, sizeof(pixel)));
    if (!bgfx::isValid(green))
        return false;
    if (!scene.prepare(row, pack) || !checkDevice(row, layer, name, expected))
    {
        bgfx::destroy(green);
        return false;
    }
    const auto& target = scene.target;
#if defined(M1_HDR)
    hdr::Fixture probe;
    const bgfx::ViewId views[] = {Scene, Ordinary, hdr::Patches, hdr::Capture, Present, Overlay, Corner};
    if (bgfx::pbr::validateFrame(bgfx::getCaps(), {views, 7, scene.size, scene.size})
        != bgfx::pbr::ValidationStatus::Ok || !probe.prepare(target))
    {
        bgfx::destroy(green);
        return false;
    }
#endif
    row[@"attachments"] = target.handles();
    row[@"bound_textures"] = @[@(bgfx::getTexture(target.fb, 0).idx), @(bgfx::getTexture(target.fb, 1).idx)];
    row[@"resources"] = @[@(scene.ramp.idx), @(green.idx), @(scene.texture.idx), @(scene.present.idx)];
    bgfx::setDebug(BGFX_DEBUG_PROFILER);
    corner.configure(32, 16, 32, 28);
    NSMutableArray* draws = row[@"draws"];
    bool ok = true;
    for (const Case& test : cases)
    {
        Report draw = [@{@"case": @(test.name), @"distance": @(test.distance)} mutableCopy];
        if (!record(test, scene, green, draw))
        {
            ok = false;
            break;
        }
#if defined(M1_HDR)
        if (!probe.record(scene, test.distance == 9, draw))
        {
            ok = false;
            break;
        }
#endif
        callbacks.capture = [@(test.name) stringByAppendingString:@".bgra"];
        callbacks.saved = false;
        bgfx::requestScreenShot(Back, test.name);
        ok = advanceTargetFrame() && checkDevice(row, layer, name, expected)
            && callbacks.saved && callbacks.width == target.width && callbacks.height == target.height;
        callbacks.capture = nil;
        readProfile(draws.lastObject);
        draw[@"frame_id"] = frameIds.lastObject;
        draw[@"registry_id"] = row[@"adapter"][@"registry_id"];
        [draws addObject:draw];
        if (!ok)
            break;
    }
#if defined(M1_HDR)
    ok = probe.finish(draws, readProfile) && ok;
#endif
    bgfx::setViewOrder(Scene, 2, nullptr);
    for (ViewId view : cases[0].order)
        bgfx::resetView(view);
    bgfx::setDebug(BGFX_DEBUG_NONE);
    bgfx::destroy(green);
    return ok;
}
} // namespace mixed
