// FRAME-03 host fixture. Each negative case starts with the original pair live.
enum class Fault { None, NoSampling, NoRendering, NoDepth, Color, WrongDepthSize, FrameBuffer, Depth };

struct Request
{
    const char* name;
    bgfx::pbr::Extent color, depth;
    unsigned colorSamples = 1, depthSamples = 1;
    Fault fault = Fault::None;
};

static NSArray* dimensions(bgfx::pbr::Extent size, unsigned samples)
{
    return @[@(size.width), @(size.height), @(samples)];
}

static const char* preflight(const Request& request)
{
    using Check = bgfx::pbr::ValidationStatus;
    bgfx::Caps caps = *bgfx::getCaps();
    if (request.fault == Fault::NoSampling)
        caps.formats[Format::RGBA16F] &= ~BGFX_CAPS_FORMAT_TEXTURE_2D;
    if (request.fault == Fault::NoRendering)
        caps.formats[Format::RGBA16F] &= ~BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER;
    if (request.fault == Fault::NoDepth)
        caps.formats[Format::D24S8] &= ~BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER;
    const bgfx::ViewId views[] = {1, 2};
    switch (bgfx::pbr::validateFrame(&caps, {views, 2, request.color, request.depth}))
    {
    case Check::Ok: break;
    case Check::Suspended: return "suspended";
    case Check::IncompatibleTarget: return "size";
    case Check::UnsupportedColor: return "unsupported-color";
    case Check::UnsupportedDepth: return "unsupported-depth";
    default: return "invalid-plan";
    }
    // Neither the uint16_t allocation API nor the backend's MSAA clamping
    // may silently change the requested pair.
    if (request.color.width > UINT16_MAX || request.color.height > UINT16_MAX)
        return "size";
    if (request.colorSamples != 1 || request.depthSamples != 1)
        return "samples";
    return nullptr;
}

struct TargetPair
{
    bgfx::TextureHandle color = BGFX_INVALID_HANDLE;
    bgfx::TextureHandle depth = BGFX_INVALID_HANDLE;
    bgfx::FrameBufferHandle fb = BGFX_INVALID_HANDLE;
    uint16_t width = 0, height = 0;

    NSArray* handles() const { return @[@(color.idx), @(depth.idx), @(fb.idx)]; }

    void release(NSMutableArray* events)
    {
        // createFrameBuffer(..., false) leaves both caller references intact.
        if (bgfx::isValid(fb))
        {
            bgfx::destroy(fb);
            [events addObject:[NSString stringWithFormat:@"-framebuffer:%u", fb.idx]];
        }
        if (bgfx::isValid(depth))
        {
            bgfx::destroy(depth);
            [events addObject:[NSString stringWithFormat:@"-depth:%u", depth.idx]];
        }
        if (bgfx::isValid(color))
        {
            bgfx::destroy(color);
            [events addObject:[NSString stringWithFormat:@"-color:%u", color.idx]];
        }
        *this = {};
    }
};

// Faults substitute an invalid handle at the allocation boundary. The same
// cleanup path handles real invalid returns. No frame or view belongs here.
static const char* replaceTargets(TargetPair& active, const Request& request, NSMutableArray* events)
{
    if (const char* error = preflight(request))
        return error;

    TargetPair next;
    next.width = uint16_t(request.color.width);
    next.height = uint16_t(request.color.height);
    if (request.fault != Fault::Color)
        next.color = bgfx::createTexture2D(next.width, next.height, false, 1, Format::RGBA16F, BGFX_TEXTURE_RT);
    if (!bgfx::isValid(next.color))
    {
        [events addObject:@"color:failed"];
        return "color-failed";
    }
    [events addObject:[NSString stringWithFormat:@"color:%u", next.color.idx]];

    // Bypass size preflight in this control only, to exercise the actual
    // attachment validator with two individually valid, incompatible textures.
    const uint16_t depthHeight = next.height - (request.fault == Fault::WrongDepthSize);
    if (request.fault != Fault::Depth)
        next.depth = bgfx::createTexture2D(next.width, depthHeight, false, 1, Format::D24S8, BGFX_TEXTURE_RT);
    if (!bgfx::isValid(next.depth))
    {
        [events addObject:@"depth:failed"];
        next.release(events);
        return "depth-failed";
    }
    [events addObject:[NSString stringWithFormat:@"depth:%u", next.depth.idx]];

    bgfx::Attachment pair[2];
    pair[0].init(next.color, bgfx::Access::Write, 0, 1, 0, BGFX_ATTACHMENT_NONE);
    pair[1].init(next.depth, bgfx::Access::Write, 0, 1, 0, BGFX_ATTACHMENT_NONE);
    if (!bgfx::isFrameBufferValid(2, pair))
    {
        [events addObject:@"invalid"];
        next.release(events);
        return "incompatible";
    }
    [events addObject:@"valid"];
    if (request.fault != Fault::FrameBuffer)
        next.fb = bgfx::createFrameBuffer(2, pair, false);
    if (!bgfx::isValid(next.fb))
    {
        [events addObject:@"framebuffer:failed"];
        next.release(events);
        return "framebuffer-failed";
    }
    [events addObject:[NSString stringWithFormat:@"framebuffer:%u", next.fb.idx]];
    active.release(events);
    active = next;
    return "ok";
}

static NSArray* targetCounts()
{
    const auto& stats = *bgfx::getStats();
    return @[@(stats.numTextures), @(stats.numFrameBuffers)];
}

static unsigned targetFrames = 0;

static bool advanceTargetFrame()
{
    @autoreleasepool
    {
        hostFrame();
        ++targetFrames;
        [CATransaction flush];
        return bgfx::getRendererType() == Renderer::Metal && bgfx::getCaps()->rendererType == Renderer::Metal;
    }
}

#if defined(M1_TARGET_PROBES)
static bool drainTargets()
{
    // Allow queued creates and deferred handle releases to reach getStats().
    return advanceTargetFrame() && advanceTargetFrame() && advanceTargetFrame();
}

#include "target_sample.inl"

static bool probeTargets(Report row, CAMetalLayer* layer, const bgfx::SwapChain& swap,
                         Callbacks& callbacks, NSString* name, uint64_t expected)
{
    using Extent = bgfx::pbr::Extent;
    constexpr Extent small{2560, 1440}, wide{3440, 1440}, zero{0, 1440};
    const Extent over{bgfx::getCaps()->limits.maxTextureSize + 1, 1440};
    const Request requests[] = {
        {"initial", small, small},
        {"width", wide, {3441, 1440}},
        {"height", wide, {3440, 1439}},
        {"zero", zero, zero},
        {"over-limit", over, over},
        {"mixed-samples", wide, wide, 1, 2},
        {"unsupported-samples", wide, wide, 3, 3},
        {"multisampled", wide, wide, 2, 2},
        {"no-sampling", wide, wide, 1, 1, Fault::NoSampling},
        {"no-rendering", wide, wide, 1, 1, Fault::NoRendering},
        {"no-depth", wide, wide, 1, 1, Fault::NoDepth},
        {"first-allocation", wide, wide, 1, 1, Fault::Color},
        {"invalid-pair", wide, wide, 1, 1, Fault::WrongDepthSize},
        {"framebuffer-allocation", wide, wide, 1, 1, Fault::FrameBuffer},
        {"second-allocation", wide, wide, 1, 1, Fault::Depth},
        {"replacement", wide, wide},
    };

    const bool sampling = bgfx::isTextureValid(0, false, 1, Format::RGBA16F, BGFX_TEXTURE_NONE);
    const bool colorRT = bgfx::isTextureValid(0, false, 1, Format::RGBA16F, BGFX_TEXTURE_RT);
    const bool depthRT = bgfx::isTextureValid(0, false, 1, Format::D24S8, BGFX_TEXTURE_RT);
    NSMutableArray* cases = [NSMutableArray array];
    NSMutableArray* samples = [NSMutableArray array];
    NSMutableArray* teardown = [NSMutableArray array];
    Report targets = [@{@"cases": cases, @"samples": samples, @"teardown": teardown,
                        @"baseline": targetCounts(),
                        @"texture_checks": @{@"sampling": @(sampling), @"color_rt": @(colorRT),
                                             @"depth_rt": @(depthRT)}} mutableCopy];
    row[@"targets"] = targets;
    if (!sampling || !colorRT || !depthRT)
        return false;

    TargetPair active;
    bool ok = true;
    for (const Request& request : requests)
    {
        NSMutableArray* events = [NSMutableArray array];
        const char* status = replaceTargets(active, request, events);
        [cases addObject:@{@"name": @(request.name), @"status": @(status),
                           @"color": dimensions(request.color, request.colorSamples),
                           @"depth": dimensions(request.depth, request.depthSamples),
                           @"events": events, @"active": active.handles()}];
        if (!bgfx::isValid(active.fb))
        {
            ok = false;
            break;
        }

        // Deliberately use a different signal on the retained framebuffer.
        // A stale screenshot or clamped target cannot reproduce all three.
        const float red = request.fault == Fault::Depth ? 4.0f :
            (0 == std::strcmp(status, "ok") ? (active.width == small.width ? 1.0f : 2.0f) : 0.0f);
        if (red == 0.0f)
            continue;
        const auto color = bgfx::getTexture(active.fb, 0);
        const auto depth = bgfx::getTexture(active.fb, 1);
        ok = color.idx == active.color.idx && depth.idx == active.depth.idx && drainTargets()
            && sampleTarget(active.fb, color, active.width, active.height, red, swap, callbacks)
            && checkDevice(row, layer, name, expected);
        [samples addObject:@{@"active": active.handles(), @"extent": @[@(active.width), @(active.height)],
                             @"attached": @[@(color.idx), @(depth.idx)], @"counts": targetCounts(),
                             @"red": @(red), @"pixel_bgra": callbacks.pixel ?: @[]}];
        if (!ok)
            break;
    }
    active.release(teardown);
    const bool settled = drainTargets() && checkDevice(row, layer, name, expected);
    targets[@"settled"] = targetCounts();
    row[@"frames"] = @([row[@"frames"] unsignedIntValue] + targetFrames);
    row[@"after"] = @(bgfx::getRendererName(bgfx::getRendererType()));
    return ok && settled;
}
#endif
