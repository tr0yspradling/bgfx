// FRAME-01. The T04 host runs inline. A separate frame flushes creation
// before either pass uses its pipeline. All handles below belong to this host.
#if defined(M1_ORIENTATION)
#include "orientation_macos.inl"
#endif
struct ShaderDraw
{
#if defined(M1_ORIENTATION)
    const bgfx::pbr::Extent size;
#endif
    TargetPair target;
    bgfx::ProgramHandle texture = BGFX_INVALID_HANDLE;
    bgfx::ProgramHandle present = BGFX_INVALID_HANDLE;
    bgfx::TextureHandle ramp = BGFX_INVALID_HANDLE;
    bgfx::UniformHandle input = BGFX_INVALID_HANDLE;
    bgfx::UniformHandle hdrInput = BGFX_INVALID_HANDLE;

    ~ShaderDraw()
    {
        if (bgfx::isValid(present))
            bgfx::destroy(present);
        if (bgfx::isValid(texture))
            bgfx::destroy(texture);
        if (bgfx::isValid(input))
            bgfx::destroy(input);
        if (bgfx::isValid(hdrInput))
            bgfx::destroy(hdrInput);
        if (bgfx::isValid(ramp))
            bgfx::destroy(ramp);
        target.release(nil);
    }

    bool prepare(Report row, const ShaderPack& pack)
    {
#if defined(M1_ORIENTATION)
        row[@"conventions"] = orientation::conventions(float(size.width)/size.height);
#else
        constexpr bgfx::pbr::Extent size{2560, 1440};
#endif
        if (!bgfx::isTextureValid(0, false, 1, Format::RGBA16F, BGFX_TEXTURE_NONE)
            || !bgfx::isTextureValid(0, false, 1, Format::RGBA16F, BGFX_TEXTURE_RT)
            || !bgfx::isTextureValid(0, false, 1, Format::D24S8, BGFX_TEXTURE_RT)
            || std::strcmp(replaceTargets(target, {"shader", size, size}, nil), "ok"))
            return false;
        row[@"target"] = dimensions({target.width, target.height}, 1);

#if defined(M1_ORIENTATION)
        ramp = orientation::atlas();
#else
        // Exact binary16 values. The brightest band detects clipping before presentation.
        constexpr uint16_t levels[] = {0, 0x1800, 0x2400, 0x2c00, 0x3400, 0x3800, 0x3c00, 0x4400};
        uint16_t pixels[8][4];
        for (unsigned i = 0; i < 8; ++i)
        {
            pixels[i][0] = pixels[i][1] = pixels[i][2] = levels[i];
            pixels[i][3] = 0x3c00;
        }
        ramp = bgfx::createTexture2D(8, 1, false, 1, Format::RGBA16F, BGFX_TEXTURE_NONE,
                                     bgfx::copy(pixels, sizeof(pixels)));
#endif
        input = bgfx::createUniform("s_linearInput", bgfx::UniformType::Sampler);
        hdrInput = bgfx::createUniform("s_linearHDR", bgfx::UniformType::Sampler);
        if (!bgfx::isValid(ramp) || !bgfx::isValid(input) || !bgfx::isValid(hdrInput))
            return false;
        auto create = [](NSData* data) {
            return bgfx::createShader(bgfx::copy(data.bytes, uint32_t(data.length)));
        };
        const auto start = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
        const auto vs = create(pack.vertex), fs = create(pack.textured), display = create(pack.present);
        if (bgfx::isValid(vs) && bgfx::isValid(fs) && bgfx::isValid(display))
        {
            texture = bgfx::createProgram(vs, fs);
            present = bgfx::createProgram(vs, display);
        }
        for (auto handle : {vs, fs, display})
            if (bgfx::isValid(handle))
                bgfx::destroy(handle);
        if (!bgfx::isValid(texture) || !bgfx::isValid(present) || texture.idx == present.idx)
            return false;
        row[@"create_commands_ns"] = @(clock_gettime_nsec_np(CLOCK_UPTIME_RAW) - start);
        const auto flush = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
        if (!advanceTargetFrame())
            return false;
        row[@"creation_frame_ns"] = @(clock_gettime_nsec_np(CLOCK_UPTIME_RAW) - flush);
        return true;
    }

    bool draw(NSMutableArray* draws, const bgfx::SwapChain& swap, Callbacks& callbacks, bool reverse)
    {
#if defined(M1_ORIENTATION)
        return target.width == swap.width && target.height == swap.height
            && orientation::draw(draws, target, callbacks, reverse, texture, present, ramp, input, hdrInput);
#else
        struct Vertex { float x, y, z, u, v; };
        const float left = reverse ? 1.0f : 0.0f, right = reverse ? -1.0f : 2.0f;
        const Vertex triangles[] = {
            {-1, 1, 0.5f, left, 0}, {3, 1, 0.5f, right, 0}, {-1, -3, 0.5f, left, 2},
            {-1, 1, 0.5f, 0,    0}, {3, 1, 0.5f, 2,     0}, {-1, -3, 0.5f, 0,    2},
        };
        bgfx::VertexLayout layout;
        layout.begin().add(bgfx::Attrib::Position, 3, bgfx::AttribType::Float)
                      .add(bgfx::Attrib::TexCoord0, 2, bgfx::AttribType::Float).end();
        if (layout.getStride() != sizeof(Vertex) || bgfx::getAvailTransientVertexBuffer(6, layout) < 6)
            return false;
        bgfx::TransientVertexBuffer buffer;
        bgfx::allocTransientVertexBuffer(&buffer, 6, layout);
        std::memcpy(buffer.data, triangles, sizeof(triangles));
        callbacks.ramp = nil;
        const auto start = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
        for (bgfx::ViewId view : {1, 2})
        {
            const bool hdr = view == 1;
            bgfx::FrameBufferHandle back = BGFX_INVALID_HANDLE;
            bgfx::setViewFrameBuffer(view, hdr ? target.fb : back);
            bgfx::setViewRect(view, 0, 0, hdr ? target.width : swap.width, hdr ? target.height : swap.height);
            bgfx::setViewClear(view, BGFX_CLEAR_COLOR | (hdr ? BGFX_CLEAR_DEPTH : 0), 0xff00ffff);
            bgfx::setViewTransform(view, nullptr, nullptr);
            bgfx::setVertexBuffer(0, &buffer, hdr ? 0 : 3, 3);
            bgfx::setTexture(0, hdr ? input : hdrInput, hdr ? ramp : target.color,
                             BGFX_SAMPLER_POINT | BGFX_SAMPLER_U_CLAMP | BGFX_SAMPLER_V_CLAMP);
            bgfx::setState(BGFX_STATE_WRITE_RGB | BGFX_STATE_WRITE_A);
            bgfx::submit(view, hdr ? texture : present, 0, BGFX_DISCARD_ALL);
        }
        bgfx::requestScreenShot(BGFX_INVALID_HANDLE, "shader-ramp");
        const bool ok = advanceTargetFrame();
        const auto elapsed = clock_gettime_nsec_np(CLOCK_UPTIME_RAW) - start;
        // Metal writes m_render stats. After the next swap getStats exposes
        // them through m_submit, one frame after the inline screenshot.
        draws.lastObject[@"submissions"] = @(bgfx::getStats()->numDraw);
        [draws addObject:[@{@"frame_ns": @(elapsed), @"bgra": callbacks.ramp ?: @[]} mutableCopy]];
        bgfx::resetView(1);
        bgfx::resetView(2);
        return ok && callbacks.ramp && callbacks.width == swap.width && callbacks.height == swap.height;
#endif
    }
};

#if defined(M1_MIXED)
#include "mixed_macos.inl"
#endif

static NSArray* shaderCounts()
{
    const auto& stats = *bgfx::getStats();
    return [targetCounts() arrayByAddingObjectsFromArray:
        @[@(stats.numShaders), @(stats.numPrograms), @(stats.numUniforms)]];
}

static bool probeShaders(Report row, CAMetalLayer* layer, const bgfx::SwapChain& swap,
                         Callbacks& callbacks, NSString* name, uint64_t expected, const ShaderPack& pack)
{
    if (swap.width > UINT16_MAX || swap.height > UINT16_MAX || bgfx::getCaps()->originBottomLeft)
        return false;
    row[@"baseline"] = shaderCounts();
    row[@"swap_color_space"] = @(swap.colorSpace);
    NSMutableArray* draws = [NSMutableArray array];
    row[@"draws"] = draws;
    bool ok;
    {
#if defined(M1_ORIENTATION)
        ShaderDraw scene{.size = {swap.width, swap.height}};
#else
        ShaderDraw scene;
#endif
#if defined(M1_MIXED)
        ok = mixed::run(scene, row, pack, callbacks, layer, name, expected);
#else
        ok = scene.prepare(row, pack) && checkDevice(row, layer, name, expected)
            && scene.draw(draws, swap, callbacks, false) && checkDevice(row, layer, name, expected)
            && scene.draw(draws, swap, callbacks, true) && checkDevice(row, layer, name, expected);
#endif
    }
    const bool advanced = advanceTargetFrame();
#if defined(M1_HDR)
    // The readback drain collected the final profile on the first swap.
#elif defined(M1_MIXED)
    mixed::readProfile(draws.lastObject);
#else
    draws.lastObject[@"submissions"] = @(bgfx::getStats()->numDraw);
#endif
    const bool drained = advanced && advanceTargetFrame() && advanceTargetFrame();
    row[@"settled"] = shaderCounts();
    row[@"after"] = @(bgfx::getRendererName(bgfx::getRendererType()));
    row[@"frames"] = @([row[@"frames"] unsignedIntValue] + targetFrames);
    return ok && drained && checkDevice(row, layer, name, expected);
}
