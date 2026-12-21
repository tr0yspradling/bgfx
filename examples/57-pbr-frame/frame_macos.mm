// Example 57. The host mixes a PBR textured draw and a conventional draw in
// the same HDR/depth pair, then owns capture, presentation and the UI.
#include "../pbr-common/metal_host.h"
#include "../../tests/pbr/common/readback.h"
#include "../../tests/pbr/m1/shader_load.inl"
#define PBR_GEOMETRY_ONLY
#include "../../tests/pbr/m1/orientation_macos.inl"
#undef PBR_GEOMETRY_ONLY

#include <algorithm>
#include <chrono>
#include <thread>

namespace
{
using Result = pbr::ValidationStatus;
using bgfx::ViewId;
constexpr ViewId Scene = 20, Strip = 21, Patches = 23, Capture = 25, Present = 30, Overlay = 40, Corner = 50;
constexpr ViewId views[] = {Scene, Strip, Patches, Capture, Present, Overlay, Corner};
constexpr ViewId hostFirstViews[] = {Strip, Scene, Patches, Capture, Present, Overlay, Corner};
constexpr bgfx::FrameBufferHandle back = BGFX_INVALID_HANDLE;
constexpr uint64_t writeColor = BGFX_STATE_WRITE_RGB | BGFX_STATE_WRITE_A;

static pbr::FramePlan plan(pbr::Extent size, bool hostFirst = false)
{
    return {hostFirst ? hostFirstViews : views, 7, size, size, uint16_t(hostFirst)};
}

struct Programs
{
    bgfx::ProgramHandle texture = BGFX_INVALID_HANDLE, present = BGFX_INVALID_HANDLE;
    bgfx::UniformHandle input = BGFX_INVALID_HANDLE, hdr = BGFX_INVALID_HANDLE;
    bgfx::TextureHandle atlas = BGFX_INVALID_HANDLE, green = BGFX_INVALID_HANDLE, gray = BGFX_INVALID_HANDLE;

    bgfx::VertexLayout layout;
    bgfx::VertexLayoutHandle format = BGFX_INVALID_HANDLE;

    bool load(const ShaderPack& pack)
    {
        // Hold the host layout explicitly. A layout first created by a
        // transient allocation is otherwise cached until bgfx shutdown.
        layout.begin().add(bgfx::Attrib::Position, 3, bgfx::AttribType::Float)
                      .add(bgfx::Attrib::TexCoord0, 2, bgfx::AttribType::Float).end();
        format = bgfx::createVertexLayout(layout);
        if (!bgfx::isValid(format))
            return false;
        auto stage = [](NSData* data) {
            return bgfx::createShader(bgfx::copy(data.bytes, uint32_t(data.length)));
        };
        const auto vs = stage(pack.vertex), fs = stage(pack.textured), display = stage(pack.present);
        if (bgfx::isValid(vs) && bgfx::isValid(fs) && bgfx::isValid(display))
        {
            texture = bgfx::createProgram(vs, fs);
            present = bgfx::createProgram(vs, display);
        }
        for (auto handle : {vs, fs, display})
            if (bgfx::isValid(handle))
                bgfx::destroy(handle);
        input = bgfx::createUniform("s_linearInput", bgfx::UniformType::Sampler);
        hdr = bgfx::createUniform("s_linearHDR", bgfx::UniformType::Sampler);
        atlas = orientation::atlas();
        const uint8_t pixel[] = {0, 255, 0, 255};
        green = bgfx::createTexture2D(1, 1, false, 1, Format::RGBA8, BGFX_TEXTURE_NONE,
                                        bgfx::copy(pixel, sizeof(pixel)));
        constexpr uint16_t colors[][4] = {
            {0x31c3,0x31c3,0x31c3,0x3c00}, {0x3c00,0x3c00,0x3c00,0x3c00},
            {0x4400,0x4400,0x4400,0x3c00},
        };
        gray = bgfx::createTexture2D(3, 1, false, 1, Format::RGBA16F, BGFX_TEXTURE_NONE,
                                     bgfx::copy(colors, sizeof(colors)));
        return bgfx::isValid(texture) && bgfx::isValid(present) && bgfx::isValid(input)
            && bgfx::isValid(hdr) && bgfx::isValid(atlas) && bgfx::isValid(green) && bgfx::isValid(gray);
    }
    ~Programs()
    {
        if (bgfx::isValid(format))
            bgfx::destroy(format);
        for (auto handle : {texture, present})
            if (bgfx::isValid(handle))
                bgfx::destroy(handle);
        for (auto handle : {input, hdr})
            if (bgfx::isValid(handle))
                bgfx::destroy(handle);
        for (auto handle : {atlas, green, gray})
            if (bgfx::isValid(handle))
                bgfx::destroy(handle);
    }
};

struct Session
{
    pbr::Context* context = nullptr;
    pbr::TextureRef labels{};
    bool create(const Programs& resources)
    {
        return pbr::create(context, bgfx::getCaps()) == Result::Ok
            && pbr::registerTexture(*context, resources.atlas, labels) == Result::Ok;
    }
    ~Session()
    {
        if (context)
            (void)pbr::destroy(context);
    }
};

static void bind(ViewId id, bgfx::FrameBufferHandle fb, pbr::Extent size, uint16_t clear)
{
    bgfx::setViewMode(id, bgfx::ViewMode::Sequential);
    bgfx::setViewFrameBuffer(id, fb);
    bgfx::setViewRect(id, 0, 0, uint16_t(size.width), uint16_t(size.height));
    bgfx::setViewClear(id, clear, 0x000000ff, 1.0f);
    bgfx::setViewTransform(id, nullptr, nullptr);
}

// The camera is fixed. Only the object turns about the optical axis.
// Position is already projected by the diagnostic mesh builder.
struct Pose
{
    float radians;
    bool behind, hostFirst;
    bool reflected = false, reverseRamp = false, fitRotation = false;
};

static bool record(const Programs& programs, Session& session, pbr::FrameTargets target,
                   Pose pose, Report controls)
{
    if (pbr::validateTargets(*session.context, target) != Result::Ok)
        return false;
    const auto size = target.size;
    const auto& caps = *bgfx::getCaps();
    const float aspect = float(size.width)/size.height;
    auto vertices = orientation::mesh(aspect, pose.reflected, caps);
    const uint32_t screen = uint32_t(vertices.size())-3;
    // Fit the full turn in the shorter dimension, with room for the tip.
    const float scale = pose.fitRotation ? 0.625f * std::min(1.0f, aspect) : 1.0f;
    const float s = scale * std::sin(pose.radians), c = scale * std::cos(pose.radians);
    for (uint32_t i = 0; i < screen; ++i)
    {
        auto& p = vertices[i];
        const float x = p.x*aspect;
        p.x = (c*x - s*p.y)/aspect;
        p.y = s*x + c*p.y;
    }
    // Screen space at a 1440-pixel reference height. Preserve vertical FoV.
    auto rectangle = [&](float l, float t, float r, float b, float z, bool ramp = false) {
        auto add = [&](float x, float y, float u) {
            const float sampleU = pose.reverseRamp ? 1-u : u;
            vertices.push_back({x/(720*aspect), 1-y/720, z, ramp ? sampleU : 0.5f/180,
                                ramp ? 0.5f : 120.5f/121});
        };
        add(l,t,0); add(l,b,0); add(r,t,1);
        add(r,t,1); add(l,b,0); add(r,b,1);
    };
    const float hud = pose.fitRotation ? std::min(1.0f, aspect) : 1.0f;
    rectangle(90*hud,750,1120*hud,795,orientation::depth(pose.behind ? 9 : 3, caps.homogeneousDepth));
    // Place the application cross on the label side, clear of the disk.
    const float cross = (pose.reflected ? -572 : 572)*hud;
    rectangle(cross-44*hud,772-6*hud,cross+44*hud,772+6*hud,0.5f);
    rectangle(cross-6*hud,772-44*hud,cross+6*hud,772+44*hud,0.5f);
    rectangle(-144,72,144,136,0.5f,true);
    const uint32_t count = uint32_t(vertices.size());
    const auto& layout = programs.layout;
    if (layout.getStride() != sizeof(orientation::Vertex)
        || bgfx::getAvailTransientVertexBuffer(count, layout) < count)
        return false;
    bgfx::TransientVertexBuffer buffer;
    bgfx::allocTransientVertexBuffer(&buffer, count, layout);
    std::memcpy(buffer.data, vertices.data(), count * sizeof(orientation::Vertex));
    auto* encoder = bgfx::begin();
    if (!encoder)
        return false;
    pbr::TexturedDraw object{&buffer, 0, screen, programs.texture, programs.input, session.labels,
        writeColor | BGFX_STATE_WRITE_Z | BGFX_STATE_DEPTH_TEST_LEQUAL
        | (pose.reflected ? BGFX_STATE_CULL_CW : BGFX_STATE_CULL_CCW)};
    if (controls)
    {
        auto missing = object;
        missing.program = BGFX_INVALID_HANDLE;
        controls[@"missing_variant"] = @(pbr::submitTextured(*session.context, *encoder, missing) == Result::MissingVariant);
    }
    const ViewId* order = plan(size, pose.hostFirst).views;
    bgfx::setViewOrder(Scene, 2, order);
    bind(order[0], target.framebuffer, size, BGFX_CLEAR_COLOR | BGFX_CLEAR_DEPTH);
    bind(order[1], target.framebuffer, size, BGFX_CLEAR_NONE);
    bind(Patches, target.framebuffer, size, BGFX_CLEAR_NONE);
    bind(Present, back, size, BGFX_CLEAR_NONE);
    bind(Overlay, back, size, BGFX_CLEAR_NONE);
    bind(Corner, back, size, BGFX_CLEAR_NONE);
    bgfx::setViewRect(Corner, 32, 28, 32, 16);
    auto ordinary = [&](ViewId id, uint32_t start, uint32_t n, bgfx::TextureHandle tex, uint64_t state) {
        encoder->setVertexBuffer(0, &buffer, start, n);
        encoder->setTexture(0, id == Present ? programs.hdr : programs.input, tex,
                        BGFX_SAMPLER_POINT | BGFX_SAMPLER_U_CLAMP | BGFX_SAMPLER_V_CLAMP);
        encoder->setState(state);
        encoder->submit(id, id == Present ? programs.present : programs.texture, 0, BGFX_DISCARD_ALL);
    };
    bool ok = true;
    for (ViewId id : {order[0], order[1]})
    {
        if (id == Scene)
            ok &= pbr::submitTextured(*session.context, *encoder, object) == Result::Ok;
        else
            ordinary(Strip, screen+3, 6, programs.green, writeColor | BGFX_STATE_WRITE_Z | BGFX_STATE_DEPTH_TEST_LESS);
    }
    ordinary(Patches, screen+21, 6, programs.gray, writeColor);
    ordinary(Present, screen, 3, target.color, writeColor);
    ordinary(Overlay, screen+9, 12, programs.atlas, writeColor);
    ordinary(Corner, screen, 3, programs.green, writeColor);
    bgfx::end(encoder);
    return ok;
}

static bool demo(MetalHost& host, const Programs& resources)
{
    Session session;
    if (!session.create(resources))
        return false;
    bool paused = false, behind = false;
    float angle = 0;
    auto last = std::chrono::steady_clock::now();
    while (!host.quit)
    {
        @autoreleasepool
        {
            host.events([&](unichar key) {
                if (key == ' ') paused = !paused;
                if (key == 'd') behind = !behind;
                if (key == 'r') angle = 0;
            });
            if (host.quit)
                break;
            const auto now = std::chrono::steady_clock::now();
            float dt = std::chrono::duration<float>(now-last).count();
            last = now;
            if (!paused)
                angle += std::min(dt, 0.1f)*0.25f;
            const auto size = host.resize();
            pbr::FrameTargets target;
            const auto status = pbr::prepareFrame(*session.context, plan(size, behind), target);
            if (status == Result::Suspended)
            {
                std::this_thread::sleep_for(std::chrono::milliseconds(30));
                continue;
            }
            if (status != Result::Ok)
                return false;
            const bool ok = record(resources, session, target, {angle, behind, behind, false, false, true}, nil);
            if (pbr::finishFrame(*session.context) != Result::Ok || !ok || !host.frame())
                return false;
        }
    }
    return true;
}

#include "../../tests/pbr/m1/lifecycle_macos.inl"
#include "../../tests/pbr/m1/replay_macos.inl"
} // namespace

int main(int argc, char** argv)
{
    @autoreleasepool
    {
        MetalHost host;
        const bool show = argc == 2 && !std::strcmp(argv[1], "--demo");
        const bool sequence = argc == 2 && !std::strcmp(argv[1], "--replay");
        if (!show && !sequence && (argc != 3 || std::strcmp(argv[1], "--cycles") || std::atoi(argv[2]) < 1))
            return 2;
        if (!host.identify())
            return 3;
        ShaderPack pack;
        if (NSString* issue = loadPack(host.report, pack))
        {
            std::fprintf(stderr, "ShaderLoadError: %s\n", issue.UTF8String);
            return 21;
        }
        const auto title = @"57   Mixed HDR     ·     Space   Pause      D   Depth      R   Reset      Esc   Exit";
        bool ok = host.open(title, show, NSMakeSize(1280,720), !show && !sequence) && host.drain();
        if (ok)
        {
            host.report[@"baseline"] = MetalHost::counts();
            Programs resources;
            ok = resources.load(pack) && host.drain();
            if (ok)
            {
                host.report[@"host"] = MetalHost::counts();
                if (show)
                    ok = demo(host, resources);
                else if (sequence)
                    ok = replay(host, resources);
                else
                    ok = lifecycle(host, resources, std::atoi(argv[2]));
            }
            for (auto view : views)
                bgfx::resetView(view);
            bgfx::setViewOrder(Scene, 2, nullptr);
        }
        if (host.live)
        {
            ok &= host.drain();
            host.report[@"settled"] = MetalHost::counts();
            ok &= [host.report[@"settled"] isEqual:host.report[@"baseline"]];
        }
        return host.close(ok) ? 0 : 1;
    }
}
