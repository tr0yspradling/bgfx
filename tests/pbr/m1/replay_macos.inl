// Reuse the interactive renderer. Keep the expected pixels and the definition
// of a passing sequence in a separate reader outside this process.
static bool replay(MetalHost& host, const Programs& programs)
{
    Session session;
    if (!session.create(programs))
        return false;
    bgfx::setDebug(BGFX_DEBUG_PROFILER);
    NSMutableArray* poses = [NSMutableArray array];
    host.report[@"poses"] = poses;
    struct Shot { const char* name; bool far, hostFirst, reflect; int angle; };
    constexpr Shot shots[] = {
        {"crossing-scene-first", false, false, false, 0}, {"crossing-host-first", false, true, false, 0},
        {"behind-scene-first", true, false, false, 0}, {"behind-host-first", true, true, false, 0},
        {"reflected", true, false, true, 0}, {"quarter", true, false, false, 90},
        {"reverse-quarter", true, false, false, -90},
    };
    for (uint16_t w : {2560, 3440})
    {
        [host.window setContentSize:NSMakeSize(w/2,720)];
        host.events([](unichar) {});
        const auto size = host.resize();
        if (size.width != w || size.height != 1440)
            return false;
        capture::Readback read;
        if (!read.allocate(w, 1440, Format::RGBA16F))
            return false;
        for (const auto& shot : shots)
        {
            @autoreleasepool
            {
                pbr::FrameTargets target;
                if (pbr::prepareFrame(*session.context, plan(size, shot.hostFirst), target) != Result::Ok)
                    return false;
                const Pose pose{shot.angle*0.0174532925199433f, shot.far, shot.hostFirst,
                                shot.reflect, shot.far, shot.angle != 0};
                const bool recorded = record(programs, session, target, pose, nil);
                if (pbr::finishFrame(*session.context) != Result::Ok || !recorded
                    || !read.queue(Capture, target.color))
                    return false;
                host.capture();
                bool ok = host.frame();
                const auto submitted = host.last;
                ok &= host.frame();
                NSArray* viewsExecuted = MetalHost::profile();
                while (read.waiting(host.last))
                    ok &= host.frame();
                const auto* data = read.take(host.last);
                if (!ok || !data || host.screenshot.length != size_t(w)*1440*4)
                    return false;
                NSString* name = @(shot.name);
                NSString* stem = [NSString stringWithFormat:@"%u-%@", w, name];
                NSData* linear = [NSData dataWithBytesNoCopy:const_cast<void*>(data) length:read.size()
                                               freeWhenDone:NO];
                if (![host.screenshot writeToFile:[stem stringByAppendingString:@".bgra"] atomically:YES]
                    || ![linear writeToFile:[stem stringByAppendingString:@".rgba16f"] atomically:YES])
                    return false;
                [poses addObject:@{@"width": @(w), @"height": @(size.height), @"name": name,
                    @"distance": @(shot.far ? 9 : 3), @"host_first": @(shot.hostFirst),
                    @"angle": @(shot.angle), @"reflected": @(shot.reflect), @"profile": viewsExecuted,
                    @"read": @[@(submitted), @(read.completion()), @(host.last)]}];
                host.screenshot = nil;
            }
        }
    }
    bgfx::setDebug(BGFX_DEBUG_NONE);
    return true;
}
