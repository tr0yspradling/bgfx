// Native sample host. One inline Metal render thread for AppKit, device
// inspection and captures. The feature never owns the window or advances time.
#pragma once

#import <AppKit/AppKit.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
#include <bgfx/pbr.h>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

using Format = bgfx::TextureFormat;
using Renderer = bgfx::RendererType;
using Report = NSMutableDictionary<NSString*, id>*;
namespace pbr = bgfx::pbr;

struct MetalHost final : bgfx::CallbackI
{
    NSWindow* window = nil;
    CAMetalLayer* layer = nil;
    NSData* screenshot = nil;
    Report report = [NSMutableDictionary dictionary];
    NSMutableArray* frames = [NSMutableArray array];
    bgfx::SwapChain swap{};
    uint32_t last = 0;
    uint64_t serial = 0;
    void* device = nullptr;
    void* queue = nullptr;
    bool live = false, interactive = false, quit = false;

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
                    const void* data, uint32_t size, bool flip) override
    {
        if (data && !flip && w == swap.width && h == swap.height && format == Format::BGRA8
            && pitch == w*4 && size >= uint64_t(pitch)*h)
            screenshot = [NSData dataWithBytes:data length:pitch*h];
    }
    void capture()
    {
        screenshot = nil;
        bgfx::requestScreenShot(BGFX_INVALID_HANDLE, "display");
    }

    bool identify()
    {
        const auto& info = pbr::getBuildInfo();
        if (info.queryVersion != 1 || info.structSize != sizeof(info) || !info.buildId || !*info.buildId
            || !info.forkCommit || !*info.forkCommit || info.bgfxApi != BGFX_API_VERSION
            || info.packageCompatibility != pbr::kInterfaceRevision)
            return false;
        report[@"build_id"] = @(info.buildId);
        report[@"commit"] = @(info.forkCommit);
        report[@"compatibility"] = [NSString stringWithFormat:@"pbr-%u/bgfx-%u/shader-%u/environment-%u/asset-%u",
            info.packageCompatibility, info.bgfxApi, info.shaderBinary, info.environmentSchema, info.assetSchema];
        return [report[@"build_id"] isEqual:@(PBR_EXPECT_BUILD)]
            && [report[@"commit"] isEqual:@(PBR_EXPECT_COMMIT)]
            && [report[@"compatibility"] isEqual:@(PBR_EXPECT_COMPATIBILITY)];
    }

    bool healthy() const
    {
        if (!live || bgfx::getRendererType() != Renderer::Metal
            || bgfx::getCaps()->rendererType != Renderer::Metal)
            return false;
        const auto& native = *bgfx::getInternalData();
        return device && native.context == device && queue && native.queue == queue
            && ((__bridge id<MTLDevice>)device).registryID == serial
            && ((__bridge id<MTLCommandQueue>)queue).device.registryID == serial
            && layer.device.registryID == serial && layer.pixelFormat == MTLPixelFormatBGRA8Unorm;
    }

    bool open(NSString* title, bool show, NSSize points, bool exerciseMinimize = false)
    {
        interactive = show;
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
        [NSApp finishLaunching];
        NSMutableArray* supported = [NSMutableArray array];
        Renderer::Enum types[Renderer::Count];
        const auto count = bgfx::getSupportedRenderers(Renderer::Count, types);
        for (unsigned i = 0; i < count; ++i)
            [supported addObject:@(bgfx::getRendererName(types[i]))];
        report[@"supported"] = supported;
        report[@"requested"] = @"Metal";
        report[@"init_count"] = @0;
        report[@"shutdown_count"] = @0;
        report[@"frame_ids"] = frames;
        id<MTLDevice> expected = MTLCreateSystemDefaultDevice();
        serial = expected.registryID;
        if (![supported containsObject:@"Metal"] || !CGDisplayIsOnline(CGMainDisplayID())
            || !serial || MTLCopyAllDevices().count != 1)
            return false;

        const auto style = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable
                         | NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable;
        window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, points.width, points.height)
            styleMask:style backing:NSBackingStoreBuffered defer:NO];
        window.releasedWhenClosed = NO;
        window.animationBehavior = NSWindowAnimationBehaviorNone;
        // Outside the active Space AppKit can disable miniaturization
        // for a background window. Keep automated transitions independent
        // of the foreground application without taking keyboard focus.
        if (exerciseMinimize)
            window.collectionBehavior = NSWindowCollectionBehaviorMoveToActiveSpace
                                      | NSWindowCollectionBehaviorFullScreenAuxiliary;
        window.title = title;
        layer = [CAMetalLayer layer];
        window.contentView.layer = layer;
        window.contentView.wantsLayer = YES;
        [window center];
        if (show)
        {
            [window makeKeyAndOrderFront:nil];
            [NSApp activateIgnoringOtherApps:YES];
        }
        else
            [window orderFrontRegardless];
        [window displayIfNeeded];
        const auto pixels = [window.contentView convertSizeToBacking:window.contentView.bounds.size];
        if (!window.visible || pixels.width < 1 || pixels.height < 1 || window.contentView.layer != layer)
            return false;
        layer.contentsScale = window.backingScaleFactor;
        layer.drawableSize = pixels;
        [CATransaction flush];

        bgfx::Init init;
        init.type = Renderer::Metal;
        init.fallback = false;
        init.callback = this;
        init.reset = BGFX_RESET_NONE;
        init.swapChain.nwh = (__bridge void*)layer;
        init.swapChain.width = uint32_t(pixels.width);
        init.swapChain.height = uint32_t(pixels.height);
        init.swapChain.formatColor = Format::BGRA8;
        init.swapChain.flags = BGFX_SWAP_CHAIN_NONE;
        swap = init.swapChain;
        report[@"fallback"] = @(init.fallback);
        report[@"flags"] = @(swap.flags);
        report[@"color_space"] = @(swap.colorSpace);
        bgfx::renderFrame();
        report[@"init_count"] = @1;
        live = bgfx::init(init);
        if (!live || bgfx::getRendererType() != Renderer::Metal || bgfx::getCaps()->rendererType != Renderer::Metal)
            return false;
        device = bgfx::getInternalData()->context;
        queue = bgfx::getInternalData()->queue;
        const auto& caps = *bgfx::getCaps();
        if (!healthy() || caps.vendorId != BGFX_PCI_ID_APPLE || caps.deviceId < MTLGPUFamilyApple4
            || ![expected supportsFamily:MTLGPUFamily(caps.deviceId)] || caps.originBottomLeft
            || caps.homogeneousDepth || caps.limits.maxViews <= 50)
            return false;
        report[@"actual"] = @(bgfx::getRendererName(bgfx::getRendererType()));
        report[@"device"] = expected.name;
        report[@"registry"] = @(serial);
        report[@"vendor"] = @(caps.vendorId);
        report[@"family"] = @(caps.deviceId);
        report[@"caps"] = @{@"supported": @(caps.supported), @"max_views": @(caps.limits.maxViews),
            @"max_texture": @(caps.limits.maxTextureSize), @"max_samplers": @(caps.limits.maxTextureSamplers),
            @"rgba16f": @(caps.formats[Format::RGBA16F]), @"d24s8": @(caps.formats[Format::D24S8]),
            @"rgba32f": @(caps.formats[Format::RGBA32F]), @"origin_bottom": @(caps.originBottomLeft),
            @"homogeneous": @(caps.homogeneousDepth), @"format": @(layer.pixelFormat)};
        return true;
    }

    bool frame()
    {
        @autoreleasepool
        {
            last = bgfx::frame();
            if (!interactive)
                [frames addObject:@(last)];
            [CATransaction flush];
            return healthy();
        }
    }
    bool drain()
    {
        // Let handle statistics settle. Readback has its own completion ID.
        return frame() && frame() && frame();
    }
    static NSArray* counts()
    {
        const auto& s = *bgfx::getStats();
        return @[@(s.numDynamicIndexBuffers), @(s.numDynamicVertexBuffers), @(s.numFrameBuffers),
                 @(s.numIndexBuffers), @(s.numOcclusionQueries), @(s.numPrograms), @(s.numShaders),
                 @(s.numTextures), @(s.numUniforms), @(s.numVertexBuffers), @(s.numVertexLayouts)];
    }
    static NSArray* profile()
    {
        const auto& stats = *bgfx::getStats();
        NSMutableArray* result = [NSMutableArray array];
        for (unsigned i = 0; i < stats.numViewStats; ++i)
        {
            const auto& view = stats.viewStats[i];
            [result addObject:@[@(view.view), @(view.type), @(view.numCalls)]];
        }
        return result;
    }

    template<class KeyHandler>
    void events(KeyHandler key)
    {
        while (NSEvent* e = [NSApp nextEventMatchingMask:NSEventMaskAny untilDate:nil
                inMode:NSDefaultRunLoopMode dequeue:YES])
        {
            if (e.type == NSEventTypeKeyDown)
            {
                NSString* s = [e.charactersIgnoringModifiers lowercaseString];
                if (e.keyCode == 53 || [s isEqual:@"q"])
                    quit = true;
                else if (s.length)
                    key([s characterAtIndex:0]);
            }
            else
                [NSApp sendEvent:e];
        }
        [NSApp updateWindows];
        if (!window.visible && !window.miniaturized)
            quit = true;
    }

    // Pass zero for the display's actual backing scale. Explicit layer scales
    // exercise lower resolution switching on a single Retina screen.
    pbr::Extent resize(double scale = 0)
    {
        if (window.miniaturized)
            return {};
        const NSSize points = window.contentView.bounds.size;
        const NSSize size = scale > 0 ? NSMakeSize(points.width*scale, points.height*scale)
                                      : [window.contentView convertSizeToBacking:points];
        const pbr::Extent pixels{uint32_t(size.width), uint32_t(size.height)};
        if (!pixels.width || !pixels.height)
            return {};
        if (pixels.width > bgfx::getCaps()->limits.maxTextureSize || pixels.height > bgfx::getCaps()->limits.maxTextureSize)
            return {};
        layer.contentsScale = scale > 0 ? scale : window.backingScaleFactor;
        layer.drawableSize = size;
        if (swap.width != pixels.width || swap.height != pixels.height)
        {
            swap.width = pixels.width;
            swap.height = pixels.height;
            bgfx::reset(BGFX_RESET_NONE, &swap);
            [CATransaction flush];
        }
        return pixels;
    }

    bool close(bool ok)
    {
        if (live)
        {
            report[@"device_healthy"] = @(healthy());
            ok &= healthy();
            bgfx::shutdown();
            live = false;
            report[@"shutdown_count"] = @1;
        }
        [window close];
        if (!interactive)
        {
            report[@"success"] = @(ok);
            NSData* json = [NSJSONSerialization dataWithJSONObject:report options:0 error:nil];
            ok &= json && std::fwrite(json.bytes, 1, json.length, stdout) == json.length;
        }
        return ok;
    }
};
