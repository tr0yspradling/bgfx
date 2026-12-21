// FRAME-04, run from the same executable as the interactive sample.
// A cycle uses actual AppKit miniaturization and distinct Metal drawables.
static bool checked(bool ok, const char* step)
{
    if (!ok)
        std::fprintf(stderr, "Lifecycle check failed at %s\n", step);
    return ok;
}

static bool minimized(MetalHost& host, bool value, Report cycle)
{
    // AppKit can ignore a new request during the preceding Dock transition.
    // A request alone never counts. Require exactly one matching notification
    // from our window and check its actual state before continuing.
    using Clock = std::chrono::steady_clock;
    // Switching desktops can leave the window off-Space while the rest
    // of the system is busy. Do not count that time as a simulated cycle.
    const auto deadline = Clock::now() + std::chrono::seconds(120);
    auto retry = Clock::now();
    __block unsigned completed = 0;
    unsigned attempts = 0;
    unsigned disabled = 0;
    NSNotificationCenter* center = NSNotificationCenter.defaultCenter;
    NSString* name = value ? NSWindowDidMiniaturizeNotification : NSWindowDidDeminiaturizeNotification;
    id listener = [center addObserverForName:name object:host.window queue:nil usingBlock:^(NSNotification*) {
        ++completed;
    }];
    bool ok = false;
    do
    {
        host.events([](unichar) {});
        [CATransaction flush];
        if (completed && host.window.miniaturized == value && host.window.visible != value
            && (value || host.window.onActiveSpace))
        {
            ok = completed == 1 && attempts > 0;
            break;
        }
        if (completed == 0 && Clock::now() >= retry && host.window.miniaturized != value)
        {
            if (value && (!host.window.onActiveSpace
                       || ![host.window standardWindowButton:NSWindowMiniaturizeButton].enabled))
            {
                ++disabled;
                if (!host.window.onActiveSpace)
                    [host.window orderOut:nil];
                [host.window orderFrontRegardless];
            }
            else if (value)
            {
                ++attempts;
                [host.window miniaturize:nil];
            }
            else
            {
                ++attempts;
                [host.window deminiaturize:nil];
            }
            retry = Clock::now() + std::chrono::milliseconds(500);
        }
        [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.01]];
    }
    while (Clock::now() < deadline);
    [center removeObserver:listener];
    cycle[value ? @"mini_event" : @"restore_event"] = @[@(attempts), @(completed)];
    cycle[value ? @"mini_window" : @"restore_window"] = @{
        @"active_space": @(host.window.onActiveSpace), @"visible": @(host.window.visible),
        @"miniaturized": @(host.window.miniaturized), @"disabled_checks": @(disabled)};
    return ok;
}

static bool observe(MetalHost& host, const Programs& programs, Session& session,
                    Report cycle, unsigned phase, bool save, pbr::FrameTargets& previous)
{
    const uint32_t w = phase == 2 ? 3440 : phase == 1 ? 1280 : 2560;
    const uint32_t h = phase == 1 ? 720 : 1440;
    const NSSize points = NSMakeSize(phase == 2 ? 1720 : 1280, 720);
    [host.window setContentSize:points];
    host.events([](unichar) {});
    const auto size = host.resize(phase == 1 ? 1 : 0);
    if (!checked(size.width == w && size.height == h, "drawable dimensions"))
        return false;
    pbr::FrameTargets target;
    const auto setup = plan(size, phase == 2);
    auto& ctx = *session.context;
    if (!checked(pbr::prepareFrame(ctx, setup, target) == Result::Ok, "prepare"))
        return false;
    if (phase == 0)
    {
        if (pbr::finishFrame(ctx) != Result::Ok)
            return false;
        // Enough nominal space for a new color texture, but not the depth texture.
        pbr::FrameTargets sentinel{};
        const auto failed = pbr::prepareFrame(ctx, plan({3440,1440}), sentinel, 3440ull*1440*8);
        cycle[@"second_allocation"] = @(failed == Result::AllocationFailed
            && !bgfx::isValid(sentinel.framebuffer) && !bgfx::isValid(sentinel.color));
        pbr::FrameTargets retained;
        if (!checked(pbr::prepareFrame(ctx, setup, retained, 0) == Result::Ok, "rollback"))
            return false;
        cycle[@"rollback"] = @(retained.framebuffer.idx == target.framebuffer.idx
            && retained.color.idx == target.color.idx && retained.depth.idx == target.depth.idx);
        target = retained;
    }
    if (phase > 0 && pbr::validateTargets(ctx, previous) != Result::StaleHandle)
        return false;
    if (pbr::validateTargets(ctx, target) != Result::Ok)
        return false;
    previous = target;
    capture::Readback read;
    bool ok = read.allocate(uint16_t(w), uint16_t(h), Format::RGBA16F)
        && record(programs, session, target, {0, phase == 2, phase == 2}, phase == 0 ? cycle : nil);
    if (!checked(pbr::finishFrame(ctx) == Result::Ok && ok, "record"))
        return false;
    Report row = [NSMutableDictionary dictionary];
    [cycle[@"phases"] addObject:row];
    row[@"size"] = @[@(size.width), @(size.height)];
    row[@"target_ref"] = @[@(target.epoch), @(target.generation)];
    row[@"handles"] = @[@(target.color.idx), @(target.depth.idx), @(target.framebuffer.idx)];
    row[@"bound"] = @[@(bgfx::getTexture(target.framebuffer, 0).idx), @(bgfx::getTexture(target.framebuffer, 1).idx)];
    if (!checked(read.queue(Capture, target.color) && !read.take(host.last), "queue"))
        return false;
    host.capture();
    ok = host.frame();
    const uint32_t submitted = host.last;
    // Read the submitted frame's statistics after the next inline swap.
    ok &= host.frame();
    row[@"profile"] = MetalHost::profile();
    const auto& stats = *bgfx::getStats();
    row[@"stats"] = @[@(stats.width), @(stats.height)];
    row[@"scale"] = @(host.layer.contentsScale);
    row[@"backing"] = @(host.window.backingScaleFactor);
    row[@"points"] = @[@(host.window.contentView.bounds.size.width), @(host.window.contentView.bounds.size.height)];
    row[@"drawable"] = @[@(host.layer.drawableSize.width), @(host.layer.drawableSize.height)];
    while (read.waiting(host.last))
        ok &= host.frame();
    const auto* data = static_cast<const uint16_t*>(read.take(host.last));
    row[@"read"] = @[@(submitted), @(read.completion()), @(host.last)];
    if (!checked(ok && data && host.screenshot.length == size_t(w)*h*4, "read and present"))
        return false;
    NSMutableArray* linear = [NSMutableArray array];
    NSMutableArray* display = [NSMutableArray array];
    auto inspect = [&](unsigned x, unsigned y, bool patch) {
        const auto offset = (y*w+x)*4;
        const auto* pixel = static_cast<const uint8_t*>(host.screenshot.bytes)+offset;
        [display addObject:@[@(pixel[0]), @(pixel[1]), @(pixel[2]), @(pixel[3])]];
        if (patch)
            [linear addObject:@[@(data[offset]), @(data[offset+1]), @(data[offset+2]), @(data[offset+3])]];
    };
    const int divisor = phase == 1 ? 2 : 1;
    for (int x : {-96, 0, 96})
        inspect(w/2+x/divisor, 104/divisor, true);
    for (unsigned x : {180, 405, 572})
        inspect(w/2+x/divisor, 772/divisor, false);
    inspect(48, 36, false);
    row[@"display"] = display;
    row[@"linear"] = linear;
    if (save)
    {
        NSString* path = [NSString stringWithFormat:@"cycle-%@-%u.bgra", cycle[@"index"], w];
        if (![host.screenshot writeToFile:path atomically:YES])
            return false;
    }
    host.screenshot = nil;
    return true;
}

static bool cycleOnce(MetalHost& host, const Programs& resources, Report cycle, bool save)
{
    Session session, other;
    if (!checked(session.create(resources) && other.create(resources), "create"))
        return false;
    auto& ctx = *session.context;
    cycle[@"epoch"] = @(session.labels.epoch);
    cycle[@"duplicate"] = @(pbr::create(session.context, bgfx::getCaps()) == Result::DuplicateContext);
    cycle[@"foreign"] = @(pbr::release(*other.context, session.labels) == Result::StaleHandle);
    // A replacement reservation must not accept an old job's completion.
    pbr::TextureRef canceled, upload;
    const uint8_t texel[] = {15,34,67,255};
    if (!checked(pbr::reserveTexture(ctx, canceled) == Result::Ok && pbr::release(ctx, canceled) == Result::Ok
        && pbr::reserveTexture(ctx, upload) == Result::Ok, "reserve"))
        return false;
    cycle[@"late"] = @(pbr::completeTexture(ctx, canceled, 1, 1, texel, 4) == Result::StaleHandle);
    cycle[@"stale"] = @(pbr::release(ctx, canceled) == Result::StaleHandle
        && upload.slot == canceled.slot && upload.generation != canceled.generation);
    if (!checked(pbr::completeTexture(ctx, upload, 1, 1, texel, 4) == Result::Ok, "upload"))
        return false;
    pbr::FrameTargets previous;
    if (!observe(host, resources, session, cycle, 0, save, previous)
        || !observe(host, resources, session, cycle, 1, save, previous))
        return false;
    const uint32_t frame = host.last;
    cycle[@"minimized"] = @(minimized(host, true, cycle));
    if (!checked([cycle[@"minimized"] boolValue], "AppKit minimization (requires an available Dock)"))
        return false;
    pbr::FrameTargets zero;
    const auto empty = host.resize();
    cycle[@"suspended"] = @(empty.width == 0 && empty.height == 0
        && pbr::prepareFrame(ctx, plan(empty), zero) == Result::Suspended
        && !bgfx::isValid(zero.framebuffer) && frame == host.last);
    cycle[@"restored"] = @(minimized(host, false, cycle));
    if (!checked([cycle[@"restored"] boolValue], "AppKit restoration")
        || !observe(host, resources, session, cycle, 2, save, previous))
        return false;

    // The second context borrows the first context's attachments. Destroy
    // the borrowing framebuffer, then prove the owner can bind both again.
    const auto wide = plan({3440, 1440});
    pbr::FrameTargets owner, borrowed;
    if (pbr::prepareFrame(ctx, wide, owner, 0) != Result::Ok || pbr::finishFrame(ctx) != Result::Ok)
        return false;
    pbr::BorrowedTargets inputs{owner.color, owner.depth, owner.size, Format::RGBA16F, Format::D24S8, 1};
    auto borrow = [&]() {
        return pbr::prepareBorrowedFrame(*other.context, wide, inputs, borrowed) == Result::Ok
            && pbr::finishFrame(*other.context) == Result::Ok
            && pbr::validateTargets(*other.context, borrowed) == Result::Ok
            && bgfx::getTexture(borrowed.framebuffer,0).idx == inputs.color.idx
            && bgfx::getTexture(borrowed.framebuffer,1).idx == inputs.depth.idx;
    };
    if (!borrow())
        return false;
    cycle[@"target_generation"] = @(pbr::validateTargets(ctx, previous) == Result::Ok
        && pbr::validateTargets(*other.context, owner) == Result::StaleHandle
        && pbr::validateTargets(ctx, borrowed) == Result::StaleHandle);
    const auto first = borrowed;
    inputs.depth = bgfx::createTexture2D(3440, 1440, false, 1, Format::D24S8, BGFX_TEXTURE_RT);
    const bool depthOK = bgfx::isValid(inputs.depth) && borrow()
        && pbr::validateTargets(*other.context, first) == Result::StaleHandle;
    const auto second = borrowed;
    inputs.color = bgfx::createTexture2D(3440, 1440, false, 1, Format::RGBA16F, BGFX_TEXTURE_RT);
    cycle[@"partial_pair"] = @(depthOK && bgfx::isValid(inputs.color) && borrow()
        && pbr::validateTargets(*other.context, second) == Result::StaleHandle);
    cycle[@"borrowed"] = @(pbr::destroy(other.context) == Result::Ok
        && bgfx::getTexture(owner.framebuffer,0).idx == owner.color.idx
        && bgfx::getTexture(owner.framebuffer,1).idx == owner.depth.idx);
    for (auto handle : {inputs.color, inputs.depth})
        if (bgfx::isValid(handle))
            bgfx::destroy(handle);
    for (auto view : views)
        bgfx::resetView(view);
    bgfx::setViewOrder(Scene, 2, nullptr);
    // Leave one outstanding job and one owned upload for context teardown.
    pbr::TextureRef late;
    if (pbr::reserveTexture(ctx, late) != Result::Ok || pbr::destroy(session.context) != Result::Ok
        || session.context || !session.create(resources))
        return false;
    cycle[@"destroyed"] = @(pbr::completeTexture(*session.context, late, 1, 1, texel, 4) == Result::StaleHandle
        && pbr::destroy(session.context) == Result::Ok && !session.context);
    if (!host.drain())
        return false;
    cycle[@"settled"] = MetalHost::counts();
    return checked([cycle[@"settled"] isEqual:host.report[@"host"]], "resource counts");
}

static bool lifecycle(MetalHost& host, const Programs& resources, int count)
{
    bgfx::setDebug(BGFX_DEBUG_PROFILER);
    NSMutableArray* cycles = [NSMutableArray array];
    host.report[@"cycles"] = cycles;
    for (int i = 0; i < count; ++i)
    {
        @autoreleasepool
        {
            Report cycle = [@{@"index": @(i), @"phases": [NSMutableArray array]} mutableCopy];
            [cycles addObject:cycle];
            if (!cycleOnce(host, resources, cycle, i == 0 || i == count-1))
                return false;
        }
    }
    bgfx::setDebug(BGFX_DEBUG_NONE);
    return true;
}
