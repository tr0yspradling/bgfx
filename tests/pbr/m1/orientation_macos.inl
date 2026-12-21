// FRAME-02. Original fixed geometry and atlas. All planes have constant eye
// depth so CPU perspective division preserves the T06 shader's UV interpolation.
#include <cmath>
#include <vector>

namespace orientation
{
struct Pixel { uint8_t r, g, b, a = 255; };
enum Ink { White, Mint, Rose, Amber };

static bgfx::TextureHandle atlas()
{
    if (!bgfx::isTextureValid(0, false, 1, Format::RGBA8, BGFX_TEXTURE_NONE))
        return BGFX_INVALID_HANDLE;
    Pixel pixels[121][180];
    constexpr Pixel panel{4,9,18}, edge{19,38,60};
    for (int y = 0; y < 120; ++y)
        for (int x = 0; x < 180; ++x)
            pixels[y][x] = (x == 0 || y == 0 || x == 179 || y == 119) ? edge : panel;

    // 5 by 7 glyphs in UV order. Each bit covers two texels per axis.
    constexpr uint8_t glyphs[][7] = {
        {14,17,17,31,17,17,17}, {30,17,17,30,17,17,30},
        {15,16,16,16,16,16,15}, {30,17,17,17,17,17,30}
    };
    constexpr Pixel colors[] = {{255,42,18}, {12,210,255}, {255,164,5}, {104,28,255}};
    for (int i = 0; i < 4; ++i)
    {
        const int cx = i%2 ? 165 : 15, cy = i/2 ? 105 : 15;
        for (int y = -12; y < 12; ++y)
            for (int x = -12; x < 12; ++x)
            {
                const bool stroke = x >= -5 && x < 5 && y >= -7 && y < 7
                    && (glyphs[i][(y+7)/2] & (16 >> ((x+5)/2)));
                pixels[cy+y][cx+x] = stroke ? Pixel{} : colors[i];
            }
    }
    // The final row is outside the panel UV rectangle.
    for (Pixel& p : pixels[120])
        p = Pixel{};
    pixels[120][White] = {255,255,255};
    pixels[120][Mint] = {46,255,154};
    pixels[120][Rose] = {255,20,86};
    pixels[120][Amber] = {255,128,4};
    return bgfx::createTexture2D(180, 121, false, 1, Format::RGBA8, BGFX_TEXTURE_NONE,
                                 bgfx::copy(pixels, sizeof(pixels)));
}

static float depth(float distance, bool homogeneous)
{
    // Right-handed, camera facing -Z. Leave both out-of-range values unclamped.
    constexpr float nearPlane = 1, farPlane = 10;
    const float z = farPlane * (distance - nearPlane) / ((farPlane - nearPlane) * distance);
    return homogeneous ? 2*z - 1 : z;
}

static float targetV(float v, bool bottomLeft)
{
    return bottomLeft ? 1-v : v;
}

struct Point { float x, y; };
struct Vertex { float x, y, z, u, v; };

static std::vector<Vertex> mesh(float aspect, bool reflect, const bgfx::Caps& caps)
{
    std::vector<Vertex> vertices;
    // 90 degree vertical field of view. Reflection acts on the entire object.
    auto add = [&](Point p, float z, float u, float v) {
        vertices.push_back({(reflect ? -p.x : p.x) / (-z * aspect), p.y / -z,
                            depth(-z, caps.homogeneousDepth), u, v});
    };
    auto triangle = [&](Point a, Point b, Point c, float z, Ink ink) {
        for (Point p : {a, b, c})
            add(p, z, (ink + 0.5f)/180, 120.5f/121);
    };
    constexpr float bottom = 120.0f/121;
    add({-9, 6}, -8, 0, 0);
    add({ 9, 6}, -8, 1, 0);
    add({-9,-6}, -8, 0, bottom);
    add({ 9, 6}, -8, 1, 0);
    add({ 9,-6}, -8, 1, bottom);
    add({-9,-6}, -8, 0, bottom);
    triangle({9,2}, {12,0}, {9,-2}, -8, White);

    // Submit near first. Painter's order alone would leave amber at the overlap.
    triangle({0,-0.5f}, {0.5f,0.75f}, {1,-0.5f}, -2, Rose);
    triangle({1,-1.5f}, {2,1}, {3,-1.5f}, -4, Amber);
    triangle({-1.5f,2}, {-1,2.5f}, {-0.5f,2}, -4, White);
    triangle({ 1.5f,2}, { 1,2.5f}, { 0.5f,2}, -4, White); // Reverse winding.

    // Equal angular sizes, varying distance. Both exterior markers must vanish.
    auto marker = [&](float x, float distance) {
        const float s = distance/24;
        triangle({(x-2)*s,-23*s}, {x*s,-19*s}, {(x+2)*s,-23*s}, -distance, White);
    };
    marker(-15, 0.9f);
    marker(-5, 1.1f);
    marker(5, 9);
    marker(15, 11);

    auto rim = [](int i) -> Point {
        const float angle = -(i%128) * (6.28318530718f/128);
        return {-2 + std::cos(angle), std::sin(angle)};
    };
    for (int i = 0; i < 128; ++i)
        triangle({-2,0}, rim(i), rim(i+1), -4, Mint);

    // Presentation uses the render-target origin independently of mesh UVs.
    const float topV = targetV(0, caps.originBottomLeft);
    vertices.push_back({-1, 1, 0.5f, 0, topV});
    vertices.push_back({ 3, 1, 0.5f, 2, topV});
    vertices.push_back({-1,-3, 0.5f, 0, targetV(2, caps.originBottomLeft)});
    return vertices;
}

#if !defined(PBR_GEOMETRY_ONLY)
// Metal reports both flags false. Exercise their wiring through the vertex
// builder independently, without overriding any native capabilities.
static NSDictionary* conventions(float aspect)
{
    NSMutableDictionary* cases = [NSMutableDictionary dictionary];
    for (bool homogeneous : {false, true})
        for (bool bottom : {false, true})
        {
            bgfx::Caps caps{};
            caps.homogeneousDepth = homogeneous;
            caps.originBottomLeft = bottom;
            const auto vertices = mesh(aspect, false, caps);
            if (vertices.size() < 3)
                return @{};
            NSMutableArray* values = [@[@(depth(1, homogeneous)), @(depth(2, homogeneous)),
                                        @(depth(10, homogeneous))] mutableCopy];
            // Only the four clip triangles lie below the panel's bottom edge.
            const size_t screen = vertices.size() - 3;
            for (size_t i = 0; i < screen; i += 3)
                if (vertices[i].y < -0.75f)
                    [values addObject:@(vertices[i].z)];
            for (size_t i = screen; i < vertices.size(); ++i)
                [values addObject:@(vertices[i].v)];
            cases[[NSString stringWithFormat:@"%d%d", homogeneous, bottom]] = values;
        }
    return cases;
}

static bool draw(NSMutableArray* draws, const TargetPair& target, Callbacks& callbacks, bool reflect,
                 bgfx::ProgramHandle texture, bgfx::ProgramHandle present, bgfx::TextureHandle labels,
                 bgfx::UniformHandle input, bgfx::UniformHandle hdrInput)
{
    const auto vertices = mesh(float(target.width)/target.height, reflect, *bgfx::getCaps());
    const uint32_t count = uint32_t(vertices.size());
    bgfx::VertexLayout layout;
    layout.begin().add(bgfx::Attrib::Position, 3, bgfx::AttribType::Float)
                  .add(bgfx::Attrib::TexCoord0, 2, bgfx::AttribType::Float).end();
    if (layout.getStride() != sizeof(Vertex) || bgfx::getAvailTransientVertexBuffer(count, layout) < count)
        return false;
    bgfx::TransientVertexBuffer buffer;
    bgfx::allocTransientVertexBuffer(&buffer, count, layout);
    std::memcpy(buffer.data, vertices.data(), count * sizeof(Vertex));
    callbacks.capture = reflect ? @"reflected.bgra" : @"normal.bgra";
    callbacks.saved = false;
    // LEQUAL exposes a clipped far marker incorrectly clamped to clear depth.
    const uint64_t depthState = BGFX_STATE_WRITE_Z | BGFX_STATE_DEPTH_TEST_LEQUAL
        | (reflect ? BGFX_STATE_CULL_CW : BGFX_STATE_CULL_CCW);
    for (bgfx::ViewId id : {1, 2})
    {
        const bool hdr = id == 1;
        bgfx::FrameBufferHandle back = BGFX_INVALID_HANDLE;
        bgfx::setViewFrameBuffer(id, hdr ? target.fb : back);
        bgfx::setViewRect(id, 0, 0, target.width, target.height);
        bgfx::setViewClear(id, BGFX_CLEAR_COLOR | (hdr ? BGFX_CLEAR_DEPTH : 0), 0x000000ffu, 1.0f);
        bgfx::setViewTransform(id, nullptr, nullptr);
        bgfx::setVertexBuffer(0, &buffer, hdr ? 0 : count-3, hdr ? count-3 : 3);
        bgfx::setTexture(0, hdr ? input : hdrInput, hdr ? labels : target.color,
                         BGFX_SAMPLER_POINT | BGFX_SAMPLER_U_CLAMP | BGFX_SAMPLER_V_CLAMP);
        bgfx::setState(BGFX_STATE_WRITE_RGB | BGFX_STATE_WRITE_A | (hdr ? depthState : 0));
        bgfx::submit(id, hdr ? texture : present, 0, BGFX_DISCARD_ALL);
    }
    bgfx::requestScreenShot(BGFX_INVALID_HANDLE, "orientation");
    const bool ok = advanceTargetFrame();
    callbacks.capture = nil;
    draws.lastObject[@"submissions"] = @(bgfx::getStats()->numDraw);
    [draws addObject:[@{@"reflected": @(reflect), @"depth_state": @(depthState),
                        @"object_triangles": @((count-3)/3)} mutableCopy]];
    bgfx::resetView(1);
    bgfx::resetView(2);
    return ok && callbacks.saved && callbacks.width == target.width && callbacks.height == target.height;
}
#endif
} // namespace orientation
