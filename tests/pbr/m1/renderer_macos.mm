// M1-T04. The host owns the window, backend selection and frame boundary.
#include <bgfx/pbr.h>
#import <AppKit/AppKit.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>

#include <charconv>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <unistd.h>

using Renderer = bgfx::RendererType;
using Format = bgfx::TextureFormat;
using Report = NSMutableDictionary<NSString*, id>*;

static int emit(NSDictionary* row, int status)
{
    NSData* bytes = [NSJSONSerialization dataWithJSONObject:row options:0 error:nil];
    if (!bytes || std::fwrite(bytes.bytes, 1, bytes.length, stdout) != bytes.length)
        return 1;
    std::putchar('\n');
    return status;
}

static int reject(Report row, NSString* message, int status = 1)
{
    row[@"diagnostic"] = message;
    std::fprintf(stderr, "%s\n", message.UTF8String);
    return emit(row, status);
}

static NSDictionary* identify(id<MTLDevice> device)
{
    return @{@"name": device.name ?: @"", @"registry_id": @(device.registryID)};
}

static int inventory()
{
    NSMutableArray* devices = [NSMutableArray array];
    for (id<MTLDevice> device in MTLCopyAllDevices())
        [devices addObject:identify(device)];
    return emit(@{@"devices": devices, @"default": identify(MTLCreateSystemDefaultDevice()),
                  @"display_online": @(CGDisplayIsOnline(CGMainDisplayID()) != 0)}, 0);
}

struct Callbacks final : bgfx::CallbackI
{
    NSArray* pixel = nil;
#if defined(M1_ORIENTATION)
    NSString* capture = nil;
    bool saved = false;
#elif defined(M1_SHADER_PROBES)
    NSArray* ramp = nil;
#endif
    uint32_t width = 0, height = 0;

    void fatal(const char*, uint16_t, bgfx::Fatal::Enum code, const char* message) override
    {
        std::fprintf(stderr, "bgfx fatal %d: %s\n", int(code), message);
        std::_Exit(2);
    }

    void traceVargs(const char*, uint16_t, const char* format, va_list args) override
    {
        std::vfprintf(stderr, format, args);
    }

    void screenShot(const char*, uint32_t w, uint32_t h, uint32_t pitch, Format::Enum format,
                    const void* data, uint32_t size, bool flip [[maybe_unused]]) override
    {
        if (!data || !w || !h || format != Format::BGRA8 || pitch < uint64_t(w) * 4
            || uint64_t(pitch) * h > size)
            return;
        const auto* p = static_cast<const uint8_t*>(data) + (h / 2) * pitch + (w / 2) * 4;
        pixel = @[@(p[0]), @(p[1]), @(p[2]), @(p[3])];
#if defined(M1_ORIENTATION)
        if (capture && !flip && pitch == w * 4)
            saved = [[NSData dataWithBytes:data length:pitch * h] writeToFile:capture atomically:YES];
#elif defined(M1_SHADER_PROBES)
        NSMutableArray* samples = [NSMutableArray array];
        const auto* line = static_cast<const uint8_t*>(data) + (h / 2) * pitch;
        for (unsigned i = 1; i < 16; i += 2)
        {
            const auto* bgra = line + (w * i / 16) * 4;
            [samples addObject:@[@(bgra[0]), @(bgra[1]), @(bgra[2]), @(bgra[3])]];
        }
        ramp = samples;
#endif
        width = w;
        height = h;
    }
};

static NSDictionary* capabilities(const bgfx::Caps& caps)
{
    using Space = bgfx::ColorSpace;
    const auto& limits = caps.limits;
    const auto& color = caps.colorSpace;
    return @{
        @"supported": @(caps.supported),
        @"homogeneous_depth": @(caps.homogeneousDepth),
        @"origin_bottom_left": @(caps.originBottomLeft),
        @"limits": @{@"maxViews": @(limits.maxViews), @"maxDrawCalls": @(limits.maxDrawCalls),
                     @"maxTextureSize": @(limits.maxTextureSize),
                     @"maxFrameBuffers": @(limits.maxFrameBuffers),
                     @"maxFBAttachments": @(limits.maxFBAttachments)},
        @"formats": @{@"BGRA8": @(caps.formats[Format::BGRA8]),
                      @"RGBA16F": @(caps.formats[Format::RGBA16F]),
                      @"D24S8": @(caps.formats[Format::D24S8])},
        @"color_space": @{@"Srgb": @(color[Space::Srgb]), @"DisplayP3": @(color[Space::DisplayP3]),
                          @"ScRgb": @(color[Space::ScRgb]), @"Bt2100Pq": @(color[Space::Bt2100Pq]),
                          @"Bt2100Hlg": @(color[Space::Bt2100Hlg])}
    };
}

static bool checkDevice(Report row, CAMetalLayer* layer, NSString* name, uint64_t expected)
{
    const auto& caps = *bgfx::getCaps();
    if (bgfx::getRendererType() != Renderer::Metal || caps.rendererType != Renderer::Metal)
        return false;
    const auto& native = *bgfx::getInternalData();
    if (!native.context || !native.queue)
        return false;
#if defined(M1_MIXED)
    // A second context or queue on the same GPU would have the same registry ID.
    static const auto first = native;
    if (native.context != first.context || native.queue != first.queue)
        return false;
#endif
    id<MTLDevice> device = (__bridge id<MTLDevice>)native.context;
    id<MTLCommandQueue> queue = (__bridge id<MTLCommandQueue>)native.queue;
    // At this pin, Apple deviceId is a Metal GPU family enum.
    const bool family = caps.deviceId >= MTLGPUFamilyApple4 && caps.deviceId <= MTLGPUFamilyApple10
        && [device supportsFamily:static_cast<MTLGPUFamily>(caps.deviceId)];
    row[@"adapter"] = @{@"name": device.name ?: @"", @"registry_id": @(device.registryID),
                        @"queue_registry_id": @(queue.device.registryID),
                        @"layer_registry_id": @(layer.device.registryID),
                        @"vendor_id": @(caps.vendorId), @"device_id": @(caps.deviceId),
                        @"family_supported": @(family)};
    return family && caps.vendorId == BGFX_PCI_ID_APPLE && [device.name isEqualToString:name]
        && device.registryID == expected && queue.device.registryID == expected
        && layer.device.registryID == expected;
}

#if defined(M1_MIXED)
static NSMutableArray<NSNumber*>* frameIds;
#endif

static void hostFrame()
{
#if defined(M1_MIXED)
    [frameIds addObject:@(bgfx::frame())];
#else
    bgfx::frame();
#endif
}

static bool clearAndCheck(Report row, NSWindow* window, CAMetalLayer* layer, const bgfx::Init& init,
                          Callbacks& callbacks, NSString* name, uint64_t expected)
{
    const auto& swap = init.swapChain;
    const auto& caps = *bgfx::getCaps();
    row[@"actual"] = @(bgfx::getRendererName(bgfx::getRendererType()));
    row[@"caps_renderer"] = @(bgfx::getRendererName(caps.rendererType));
    row[@"caps"] = capabilities(caps);
    if (!checkDevice(row, layer, name, expected))
        return false;
    bgfx::setViewRect(0, 0, 0, uint16_t(swap.width), uint16_t(swap.height));
    bgfx::setViewClear(0, BGFX_CLEAR_COLOR, 0x204060ff);
    for (unsigned frame = 1; frame <= 4; ++frame)
    {
        @autoreleasepool
        {
            while (NSEvent* event = [NSApp nextEventMatchingMask:NSEventMaskAny untilDate:nil
                inMode:NSDefaultRunLoopMode dequeue:YES])
                [NSApp sendEvent:event];
            [NSApp updateWindows];
            bgfx::touch(0);
            if (frame == 3)
                bgfx::requestScreenShot(BGFX_INVALID_HANDLE, "clear");
            hostFrame();
            [CATransaction flush];
            row[@"frames"] = @(frame);
            row[@"after"] = @(bgfx::getRendererName(bgfx::getRendererType()));
            if (!checkDevice(row, layer, name, expected))
                return false;
        }
    }
    const auto& stats = *bgfx::getStats();
    row[@"surface"] = @{@"width": @(swap.width), @"height": @(swap.height),
                        @"actual_width": @(stats.width), @"actual_height": @(stats.height),
                        @"scale": @(layer.contentsScale), @"format": @"BGRA8",
                        @"metal_pixel_format": @(layer.pixelFormat), @"samples": @1,
                        @"flags": @(swap.flags), @"reset": @(init.reset)};
    row[@"pixel_bgra"] = callbacks.pixel ?: @[];
    return [callbacks.pixel isEqualToArray:@[@96, @64, @32, @255]]
        && callbacks.width == swap.width && callbacks.height == swap.height
        && stats.width == swap.width && stats.height == swap.height
        && window.visible && window.contentView.layer == layer
        && layer.pixelFormat == MTLPixelFormatBGRA8Unorm
        && layer.drawableSize.width == swap.width && layer.drawableSize.height == swap.height;
}

#if defined(M1_TARGET_PROBES) || defined(M1_SHADER_PROBES)
#include "targets_macos.inl"
#endif
#if defined(M1_SHADER_PROBES)
#include "shader_load.inl"
#include "shader_draw.inl"
#endif

static int launch(Report row, NSString* name, uint64_t expected)
{
#if defined(M1_SHADER_PROBES)
    ShaderPack pack;
    if (NSString* issue = loadPack(row, pack))
        return reject(row, [@"ShaderLoadError: " stringByAppendingString:issue], 21);
#endif
    [NSApplication sharedApplication];
    [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
    [NSApp finishLaunching];
    NSWindow* window = [[NSWindow alloc] initWithContentRect:NSMakeRect(40, 60, 320, 180)
        styleMask:NSWindowStyleMaskTitled backing:NSBackingStoreBuffered defer:NO];
    window.releasedWhenClosed = NO;
    window.title = @"M1 Metal selection";
    CAMetalLayer* layer = [CAMetalLayer layer];
    NSView* view = window.contentView;
    view.layer = layer;
    view.wantsLayer = YES;
    [window orderFrontRegardless];
    [window displayIfNeeded];
    NSSize size = [view convertSizeToBacking:view.bounds.size];
    if (!window.visible || view.layer != layer || size.width <= 0 || size.height <= 0)
    {
        [window close];
        return reject(row, @"Missing visible Metal surface.");
    }
#if defined(M1_ORIENTATION)
    const char* width = std::getenv("M1_WIDTH");
    if (!width || (std::strcmp(width, "2560") && std::strcmp(width, "3440")))
    {
        [window close];
        return reject(row, @"Invalid orientation width.");
    }
    // Use a full-resolution drawable independently of the window's point size.
    size = NSMakeSize(std::atoi(width), 1440);
#endif
    layer.contentsScale = window.backingScaleFactor;
    layer.drawableSize = size;
    [CATransaction flush];

    Callbacks callbacks;
    bgfx::Init init;
    init.type = Renderer::Metal;
    init.fallback = false;
    init.callback = &callbacks;
    init.reset = BGFX_RESET_NONE;
    init.swapChain.nwh = (__bridge void*)layer;
    init.swapChain.width = uint32_t(size.width);
    init.swapChain.height = uint32_t(size.height);
    init.swapChain.formatColor = Format::BGRA8;
    init.swapChain.flags = BGFX_SWAP_CHAIN_NONE;
    row[@"init_type"] = @(bgfx::getRendererName(init.type));
    row[@"init_fallback"] = @(init.fallback);
    bgfx::renderFrame(); // Keep getInternalData on the render thread alongside AppKit.
    row[@"init_count"] = @1;
    if (!bgfx::init(init))
    {
        [window close];
        return reject(row, @"Metal initialization failed.");
    }
#if defined(M1_MIXED)
    frameIds = [NSMutableArray array];
    row[@"frame_ids"] = frameIds;
#endif
    bool ok = clearAndCheck(row, window, layer, init, callbacks, name, expected);
#if defined(M1_TARGET_PROBES)
    if (ok)
        ok = probeTargets(row, layer, init.swapChain, callbacks, name, expected);
#elif defined(M1_SHADER_PROBES)
    if (ok)
        ok = probeShaders(row, layer, init.swapChain, callbacks, name, expected, pack);
#endif
    bgfx::shutdown();
    row[@"shutdown_count"] = @1;
    [window close];
    return ok ? emit(row, 0) : reject(row, @"Metal selection, surface or clear check failed.");
}

int main(int argc, char** argv)
{
    @autoreleasepool
    {
        if (argc == 2 && !std::strcmp(argv[1], "inventory"))
            return inventory();
        if (argc != 6)
            return 1;
        const bool strict = !std::strcmp(argv[1], "strict");
        const bool degrade = !std::strcmp(argv[1], "degraded");
        const auto requested = strict ? Renderer::Metal : Renderer::Direct3D12;
        NSMutableArray* supported = [NSMutableArray array];
        Report row = [@{@"pid": @(getpid()), @"requested": @(bgfx::getRendererName(requested)),
                        @"supported": supported, @"fallback": @(degrade), @"actual": NSNull.null,
                        @"frames": @0, @"init_count": @0, @"shutdown_count": @0,
                        @"diagnostic": @""} mutableCopy];
        uint64_t expected = 0;
        const char* end = argv[5] + std::strlen(argv[5]);
        const auto conversion = std::from_chars(argv[5], end, expected);
        if ((!strict && !degrade && std::strcmp(argv[1], "unavailable")) || !*argv[4]
            || conversion.ec != std::errc{} || conversion.ptr != end || !expected)
            return reject(row, @"Invalid mode or expected adapter.");

        const auto& info = bgfx::pbr::getBuildInfo();
        if (info.queryVersion != 1 || info.structSize != sizeof(info))
            return reject(row, @"Unsupported build information layout.");
        row[@"build_id"] = @(info.buildId ? info.buildId : "");
        row[@"commit"] = @(info.forkCommit ? info.forkCommit : "");
        row[@"compatibility"] = [NSString stringWithFormat:@"pbr-%u/bgfx-%u/shader-%u/environment-%u/asset-%u",
            info.packageCompatibility, info.bgfxApi, info.shaderBinary, info.environmentSchema, info.assetSchema];
        if (!*argv[2] || !*argv[3] || ![row[@"build_id"] isEqual:@(argv[2])]
            || ![row[@"commit"] isEqual:@(argv[3])] || info.bgfxApi != BGFX_API_VERSION
            || ![row[@"compatibility"] isEqual:@"pbr-1/bgfx-178/shader-14/environment-0/asset-0"])
            return reject(row, @"Development package mismatch.");

        // bgfx ranks compiled candidates even with fallback off. Reject an absent
        // backend before init, or explicitly select Metal in the degraded control.
        Renderer::Enum types[Renderer::Count];
        const auto count = bgfx::getSupportedRenderers(Renderer::Count, types);
        bool hasRequested = false, hasMetal = false;
        for (unsigned i = 0; i < count; ++i)
        {
            [supported addObject:@(bgfx::getRendererName(types[i]))];
            hasRequested |= types[i] == requested;
            hasMetal |= types[i] == Renderer::Metal;
        }
        if (!hasRequested)
        {
            if (!degrade)
                return reject(row, [NSString stringWithFormat:@"Requested renderer %@ unavailable. Fallback disabled.",
                                    row[@"requested"]], 20);
            row[@"diagnostic"] = @"Requested renderer Direct3D 12 unavailable. Using Metal.";
            std::fprintf(stderr, "%s\n", [row[@"diagnostic"] UTF8String]);
        }
        else if (!strict)
            return reject(row, @"Control renderer unexpectedly available.");
        if (!hasMetal)
            return reject(row, @"Metal unavailable.");
        return launch(row, @(argv[4]), expected);
    }
}
