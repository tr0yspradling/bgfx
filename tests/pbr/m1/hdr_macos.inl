// FRAME-03. Draw three neutral linear patches above the T07 panel. Their
// placement avoids the host viewport and all orientation and occlusion probes.
namespace hdr
{
constexpr bgfx::ViewId Patches = 23, Capture = 25;

struct Fixture
{
    bgfx::TextureHandle gray = BGFX_INVALID_HANDLE;
    capture::Readback reads[4];
    unsigned count = 0;

    ~Fixture()
    {
        if (bgfx::isValid(gray))
            bgfx::destroy(gray);
    }

    bool prepare(const TargetPair& pair)
    {
        constexpr uint16_t colors[3][4] = {
            {0x31c3, 0x31c3, 0x31c3, 0x3c00},
            {0x3c00, 0x3c00, 0x3c00, 0x3c00},
            {0x4400, 0x4400, 0x4400, 0x3c00},
        };
        gray = bgfx::createTexture2D(3, 1, false, 1, Format::RGBA16F, BGFX_TEXTURE_NONE,
                                     bgfx::copy(colors, sizeof(colors)));
        for (auto& read : reads)
            if (!read.allocate(pair.width, pair.height, Format::RGBA16F))
                return false;
        return bgfx::isValid(gray);
    }

    bool record(const ShaderDraw& scene, bool reverse, Report draw)
    {
        const auto& target = scene.target;
        const float x = 288.0f/target.width;
        const float top = 1-2.0f*72/target.height, bottom = 1-2.0f*136/target.height;
        const float l = reverse ? 1.0f : 0.0f, r = 1-l;
        const orientation::Vertex quad[] = {
            {-x,top,0,l,0}, {x,top,0,r,0}, {-x,bottom,0,l,1},
            {x,top,0,r,0}, {x,bottom,0,r,1}, {-x,bottom,0,l,1},
        };
        bgfx::VertexLayout layout;
        layout.begin().add(bgfx::Attrib::Position, 3, bgfx::AttribType::Float)
                      .add(bgfx::Attrib::TexCoord0, 2, bgfx::AttribType::Float).end();
        if (count >= 4 || bgfx::getAvailTransientVertexBuffer(6, layout) < 6)
            return false;
        bgfx::TransientVertexBuffer buffer;
        bgfx::allocTransientVertexBuffer(&buffer, 6, layout);
        std::memcpy(buffer.data, quad, sizeof(quad));
        bgfx::setViewFrameBuffer(Patches, target.fb);
        bgfx::setViewRect(Patches, 0, 0, target.width, target.height);
        bgfx::setViewClear(Patches, BGFX_CLEAR_NONE);
        bgfx::setViewTransform(Patches, nullptr, nullptr);
        bgfx::setVertexBuffer(0, &buffer);
        bgfx::setTexture(0, scene.input, gray, BGFX_SAMPLER_POINT | BGFX_SAMPLER_U_CLAMP | BGFX_SAMPLER_V_CLAMP);
        bgfx::setState(BGFX_STATE_WRITE_RGB | BGFX_STATE_WRITE_A);
        bgfx::submit(Patches, scene.texture, 0, BGFX_DISCARD_ALL);
        auto& read = reads[count];
        if (!read.queue(Capture, target.color))
            return false;
        ++count;
        const auto& region = read.destination();
        draw[@"read"] = [@{@"view": @(Capture), @"source": @(target.color.idx),
                            @"staging": @(region.handle.idx), @"ready": @(read.completion()),
                            @"bytes": @(read.size()), @"region": @[@(region.mip), @(region.x), @(region.y),
                                @(region.z), @(region.width), @(region.height)]} mutableCopy];
        return read.take([frameIds.lastObject unsignedIntValue]) == nullptr;
    }

    bool finish(NSArray* draws, void (*profile)(Report))
    {
        bool ok = count == draws.count;
        bool first = true;
        for (unsigned i = 0; i < count; ++i)
        {
            auto& read = reads[i];
            while (read.waiting([frameIds.lastObject unsignedIntValue]))
            {
                // Even a failed screenshot must not free a queued read.
                const bool advanced = advanceTargetFrame();
                ok &= advanced;
                if (first)
                    profile(draws.lastObject);
                first = false;
            }
            const uint32_t frame = [frameIds.lastObject unsignedIntValue];
            const void* bytes = read.take(frame);
            if (!bytes || !ok)
            {
                ok = false;
                continue;
            }
            Report draw = draws[i];
            draw[@"read"][@"accessed"] = @(frame);
            NSString* path = [draw[@"case"] stringByAppendingString:@".rgba16f"];
            ok &= [[NSData dataWithBytesNoCopy:const_cast<void*>(bytes) length:read.size() freeWhenDone:NO]
                writeToFile:path atomically:YES];
        }
        bgfx::resetView(Patches);
        bgfx::resetView(Capture);
        return ok;
    }
};
} // namespace hdr
