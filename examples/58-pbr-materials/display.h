// Host-owned presentation. The scene is transparent black outside geometry.
// View 3 remains available for a blit of resolved before display conversion.
#pragma once
#include <initializer_list>

struct Display
{
    bgfx::TextureHandle resolved = BGFX_INVALID_HANDLE;

    Display() = default;
    Display(const Display&) = delete;
    Display& operator=(const Display&) = delete;

    bool init(const MetalPrograms& programs)
    {
        if (started || bgfx::getCaps()->limits.maxViews <= 4)
            return false;
        started = true;
        resolvePass = programs.create(@"resolve");
        displayPass = programs.create(@"display");
        scene = bgfx::createUniform("s_sampleScene", bgfx::UniformType::Sampler);
        overlay = bgfx::createUniform("s_sampleLabels", bgfx::UniformType::Sampler);
        dimensions = bgfx::createUniform("u_sampleSize", bgfx::UniformType::Vec4);
        options = bgfx::createUniform("u_sampleDisplay", bgfx::UniformType::Vec4);
        if (!bgfx::isValid(resolvePass) || !bgfx::isValid(displayPass)
            || !bgfx::isValid(scene) || !bgfx::isValid(overlay)
            || !bgfx::isValid(dimensions) || !bgfx::isValid(options))
            return false;

        // CCW clip-space triangles, row zero at the top of a Metal target.
        constexpr float vertices[][5] = {
            {-1,  1, 0, 0, 0}, {-1, -1, 0, 0, 1}, {1, -1, 0, 1, 1},
            {-1,  1, 0, 0, 0}, { 1, -1, 0, 1, 1}, {1,  1, 0, 1, 0}
        };
        bgfx::VertexLayout layout;
        layout.begin().add(bgfx::Attrib::Position, 3, bgfx::AttribType::Float)
                      .add(bgfx::Attrib::TexCoord0, 2, bgfx::AttribType::Float).end();
        quad = bgfx::createVertexBuffer(bgfx::copy(vertices, sizeof(vertices)), layout);
        return bgfx::isValid(quad);
    }

    bool resize(unsigned width, unsigned height, unsigned ss)
    {
        if (!bgfx::isValid(quad) || !width || !height || (ss != 1 && ss != 2))
            return false;
        const unsigned limit = bgfx::getCaps()->limits.maxTextureSize / ss;
        if (width > limit || height > limit || width > UINT16_MAX || height > UINT16_MAX
            || uint64_t(width)*height > UINT32_MAX/16
            || !bgfx::isTextureValid(0, false, 1, Format::RGBA32F, BGFX_TEXTURE_RT)
            || !bgfx::isTextureValid(0, false, 1, Format::RGBA8, BGFX_TEXTURE_NONE))
            return false;
        if (w == width && h == height)
        {
            samples = ss;
            return true;
        }
        auto color = bgfx::createTexture2D(width, height, false, 1, Format::RGBA32F, BGFX_TEXTURE_RT);
        if (!bgfx::isValid(color))
            return false;
        bgfx::Attachment attachment;
        attachment.init(color, bgfx::Access::Write, 0, 1, 0, BGFX_ATTACHMENT_NONE);
        bgfx::FrameBufferHandle next = BGFX_INVALID_HANDLE;
        if (bgfx::isFrameBufferValid(1, &attachment))
            next = bgfx::createFrameBuffer(1, &attachment, false);
        if (!bgfx::isValid(next))
        {
            bgfx::destroy(color);
            return false;
        }
        auto ui = bgfx::createTexture2D(width, height, false, 1, Format::RGBA8);
        if (!bgfx::isValid(ui))
        {
            bgfx::destroy(next);
            bgfx::destroy(color);
            return false;
        }
        releaseTargets();
        target = next;
        resolved = color;
        text = ui;
        w = uint16_t(width);
        h = uint16_t(height);
        samples = ss;
        uploaded = false;
        return true;
    }

    bool labels(const uint8_t* rgba)
    {
        if (!rgba || !bgfx::isValid(text))
            return false;
        bgfx::updateTexture2D(text, 0, 0, 0, 0, w, h, bgfx::copy(rgba, uint32_t(w)*h*4));
        uploaded = true;
        return true;
    }

    bool draw(bgfx::TextureHandle source, bool diagnostic, bool showLabels)
    {
        return draw(source,diagnostic,showLabels,[](){});
    }

    // Additional display inputs are confined to the presentation draw.
    template<class Bind>
    bool draw(bgfx::TextureHandle source, bool diagnostic, bool showLabels, Bind bind)
    {
        if (!bgfx::isValid(source) || !bgfx::isValid(target) || source.idx == resolved.idx
            || (showLabels && !uploaded))
            return false;
        const float size[] = {float(w), float(h), float(samples), 0};
        const float display[] = {float(w), float(h), float(diagnostic), float(showLabels)};
        constexpr uint32_t point = BGFX_SAMPLER_POINT | BGFX_SAMPLER_UVW_CLAMP;
        bgfx::setUniform(dimensions, size);
        bgfx::setTexture(0, scene, source, point);
        submit(2, target, resolvePass);

        bgfx::setUniform(options, display);
        bgfx::setTexture(0, scene, resolved, point);
        bgfx::setTexture(1, overlay, text, point);
        bind();
        submit(4, BGFX_INVALID_HANDLE, displayPass);
        return true;
    }

    ~Display()
    {
        releaseTargets();
        if (bgfx::isValid(quad)) bgfx::destroy(quad);
        for (auto program : {resolvePass, displayPass})
            if (bgfx::isValid(program)) bgfx::destroy(program);
        for (auto uniform : {scene, overlay, dimensions, options})
            if (bgfx::isValid(uniform)) bgfx::destroy(uniform);
    }

private:
    bgfx::ProgramHandle resolvePass = BGFX_INVALID_HANDLE, displayPass = BGFX_INVALID_HANDLE;
    bgfx::UniformHandle scene = BGFX_INVALID_HANDLE, overlay = BGFX_INVALID_HANDLE;
    bgfx::UniformHandle dimensions = BGFX_INVALID_HANDLE, options = BGFX_INVALID_HANDLE;
    bgfx::VertexBufferHandle quad = BGFX_INVALID_HANDLE;
    bgfx::FrameBufferHandle target = BGFX_INVALID_HANDLE;
    bgfx::TextureHandle text = BGFX_INVALID_HANDLE;
    uint16_t w = 0, h = 0;
    unsigned samples = 1;
    bool started = false, uploaded = false;

    void releaseTargets()
    {
        if (bgfx::isValid(target)) bgfx::destroy(target);
        if (bgfx::isValid(resolved)) bgfx::destroy(resolved);
        if (bgfx::isValid(text)) bgfx::destroy(text);
    }

    void submit(bgfx::ViewId view, bgfx::FrameBufferHandle framebuffer, bgfx::ProgramHandle pass)
    {
        bgfx::setViewFrameBuffer(view, framebuffer);
        bgfx::setViewRect(view, 0, 0, w, h);
        bgfx::setViewTransform(view, nullptr, nullptr);
        bgfx::setViewClear(view, BGFX_CLEAR_NONE);
        bgfx::setViewMode(view, bgfx::ViewMode::Sequential);
        bgfx::setVertexBuffer(0, quad);
        bgfx::setState(BGFX_STATE_WRITE_RGB | BGFX_STATE_WRITE_A);
        bgfx::submit(view, pass, 0, BGFX_DISCARD_ALL);
    }
};
