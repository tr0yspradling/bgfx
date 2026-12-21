// M1-T05 uses the pinned bgfx debug-font program as a single-channel sampler.
#include "../../../src/vs_debugfont.bin.h"
#include "../../../src/fs_debugfont.bin.h"

static bool advanceTargetFrame();

static bool sampleTarget(bgfx::FrameBufferHandle fb, bgfx::TextureHandle color,
                         uint16_t width, uint16_t height, float red,
                         const bgfx::SwapChain& swap, Callbacks& callbacks)
{
    callbacks.pixel = nil;
    callbacks.width = callbacks.height = 0;
    if (!bgfx::isValid(fb) || !bgfx::isValid(color) || !width || !height
        || !swap.width || !swap.height || swap.width > UINT16_MAX || swap.height > UINT16_MAX)
        return false;

    // fs_debugfont mixes color1 and color0 by the sampled red value.
    // Extrapolation maps 1, 4 and 2 to distinct BGRA8 levels 32, 128 and 64.
    struct Vertex
    {
        float x, y, z = 0.5f;
        uint32_t color0 = 0xff202020, color1 = 0xff000000;
        float u = 0.5f, v = 0.5f;
    };
    constexpr Vertex triangle[] = {{-1, -1}, {3, -1}, {-1, 3}};
    bgfx::VertexLayout layout;
    layout.begin()
        .add(bgfx::Attrib::Position, 3, bgfx::AttribType::Float)
        .add(bgfx::Attrib::Color0, 4, bgfx::AttribType::Uint8, true)
        .add(bgfx::Attrib::Color1, 4, bgfx::AttribType::Uint8, true)
        .add(bgfx::Attrib::TexCoord0, 2, bgfx::AttribType::Float)
        .end();
    if (layout.getStride() != sizeof(Vertex) || bgfx::getAvailTransientVertexBuffer(3, layout) < 3)
        return false;

    const auto vs = bgfx::createShader(bgfx::copy(vs_debugfont_mtl, sizeof(vs_debugfont_mtl)));
    const auto fs = bgfx::createShader(bgfx::copy(fs_debugfont_mtl, sizeof(fs_debugfont_mtl)));
    bgfx::ProgramHandle program = BGFX_INVALID_HANDLE;
    if (bgfx::isValid(vs) && bgfx::isValid(fs))
        program = bgfx::createProgram(vs, fs);
    if (bgfx::isValid(vs))
        bgfx::destroy(vs);
    if (bgfx::isValid(fs))
        bgfx::destroy(fs);
    if (!bgfx::isValid(program))
        return false;
    const auto sampler = bgfx::createUniform("s_texColor", bgfx::UniformType::Sampler);
    if (!bgfx::isValid(sampler))
    {
        bgfx::destroy(program);
        return false;
    }

    bgfx::TransientVertexBuffer vertices;
    bgfx::allocTransientVertexBuffer(&vertices, 3, layout);
    std::memcpy(vertices.data, triangle, sizeof(triangle));

    constexpr bgfx::ViewId targetView = 1, sampleView = 2;
    constexpr uint8_t palette = 1;
    bgfx::setPaletteColor(palette, red, 0.0f, 0.0f, 1.0f);
    bgfx::setViewFrameBuffer(targetView, fb);
    bgfx::setViewRect(targetView, 0, 0, width, height);
    bgfx::setViewClear(targetView, BGFX_CLEAR_COLOR | BGFX_CLEAR_DEPTH, 1.0f, 0, palette);
    bgfx::touch(targetView);

    bgfx::setViewFrameBuffer(sampleView, BGFX_INVALID_HANDLE);
    bgfx::setViewRect(sampleView, 0, 0, uint16_t(swap.width), uint16_t(swap.height));
    bgfx::setViewClear(sampleView, BGFX_CLEAR_COLOR, 0xff00ffff);
    bgfx::setViewTransform(sampleView, nullptr, nullptr);
    bgfx::setVertexBuffer(0, &vertices);
    bgfx::setTexture(0, sampler, color, BGFX_SAMPLER_POINT | BGFX_SAMPLER_U_CLAMP | BGFX_SAMPLER_V_CLAMP);
    bgfx::setState(BGFX_STATE_WRITE_RGB | BGFX_STATE_WRITE_A);
    bgfx::submit(sampleView, program, 0, BGFX_DISCARD_ALL);
    bgfx::requestScreenShot(BGFX_INVALID_HANDLE, "target-sample");

    // Metal delivers the screenshot during this host's inline render frame.
    const bool advanced = advanceTargetFrame();
    bgfx::resetView(targetView);
    bgfx::resetView(sampleView);
    bgfx::destroy(sampler);
    bgfx::destroy(program);
    return advanced && callbacks.pixel && callbacks.width == swap.width && callbacks.height == swap.height;
}
