// Standalone BASE-03 fixture. The application owns its window, geometry and loop.
#include <bgfx/bgfx.h>
#include <bx/platform.h>
#include <algorithm>
#include <charconv>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <thread>
#include <vector>

#if BX_PLATFORM_WINDOWS
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <psapi.h>
#include <d3d12.h>
#include <dxgi1_2.h>
#include <wrl/client.h>
constexpr auto backend = bgfx::RendererType::Direct3D12;
#else
#include <X11/Xlib.h>
#include <unistd.h>
constexpr auto backend = bgfx::RendererType::Vulkan;
#endif
static_assert(BGFX_API_VERSION == 178);

using Bytes = std::vector<uint8_t>;
using Clock = std::chrono::steady_clock;

static Bytes readFile(const char* path)
{
    std::ifstream file(path, std::ios::binary | std::ios::ate);
    const std::streamoff length = file.tellg();
    if (length <= 0 || length > 4 * 1024 * 1024)
        return {};
    Bytes data(static_cast<size_t>(length));
    if (!file.seekg(0).read(reinterpret_cast<char*>(data.data()), length))
        return {};
    return data;
}

static bool saveLoaded(const char* path, const Bytes& data)
{
    std::ofstream file(path, std::ios::binary);
    file.write(reinterpret_cast<const char*>(data.data()), std::streamsize(data.size()));
    file.close();
    return file.good();
}

// Only accept shaderc v14 cube inputs. Skip the two varying hashes, the two raw
// binding masks, and the variable-length uniform records to check the payload.
static bool checkStage(const Bytes& b, char stage)
{
    if (b.size() < 22 || b[0] != stage || b[1] != 'S' || b[2] != 'H' || b[3] != 14)
        return false;
    size_t offset = 22;
    const unsigned count = b[20] | (b[21] << 8);
    for (unsigned i = 0; i < count; ++i)
    {
        if (offset >= b.size())
            return false;
        offset += 1 + b[offset] + 11; // name length, name, v14 uniform fields
    }
    if (offset + 8 > b.size())
        return false;
    uint32_t size = 0;
    std::memcpy(&size, b.data() + offset, sizeof(size));
    offset += sizeof(size);
    if (size < 4 || offset + size + 4 > b.size())
        return false;
    const char* magic = BX_PLATFORM_WINDOWS ? "DXBC" : "\x03\x02\x23\x07";
    return std::memcmp(b.data() + offset, magic, 4) == 0;
}

struct NativeWindow
{
#if BX_PLATFORM_WINDOWS
    HWND handle = nullptr;
    ~NativeWindow() { if (handle) DestroyWindow(handle); }
    bool setSize(bgfx::SwapChain& swap)
    {
        if (!handle)
        {
            SetProcessDPIAware();
            handle = CreateWindowExW(WS_EX_NOACTIVATE, L"STATIC", L"bgfx M0",
                WS_VISIBLE | WS_POPUP, 30, 30, swap.width, swap.height,
                nullptr, nullptr, GetModuleHandleW(nullptr), nullptr);
        }
        else if (!SetWindowPos(handle, nullptr, 0, 0, swap.width, swap.height,
                               SWP_NOACTIVATE | SWP_NOMOVE | SWP_NOZORDER))
            return false;
        swap.nwh = handle;
        RECT area{};
        return handle && GetClientRect(handle, &area) && IsWindowVisible(handle)
            && uint32_t(area.right) == swap.width && uint32_t(area.bottom) == swap.height;
    }
    bool pump()
    {
        MSG message;
        while (PeekMessageW(&message, nullptr, 0, 0, PM_REMOVE))
        {
            if (message.message == WM_QUIT || message.message == WM_CLOSE)
                return false;
            DispatchMessageW(&message);
        }
        return IsWindowVisible(handle) && !IsIconic(handle);
    }
#else
    Display* display = nullptr;
    Window handle = 0;
    ~NativeWindow()
    {
        if (handle) XDestroyWindow(display, handle);
        if (display) XCloseDisplay(display);
    }
    bool setSize(bgfx::SwapChain& swap)
    {
        if (!handle)
        {
            if (!XInitThreads() || !(display = XOpenDisplay(nullptr)))
                return false;
            handle = XCreateSimpleWindow(display, DefaultRootWindow(display), 30, 30,
                swap.width, swap.height, 0, 0, 0);
            XStoreName(display, handle, "bgfx M0");
            XMapWindow(display, handle);
        }
        else
            XResizeWindow(display, handle, swap.width, swap.height);
        swap.ndt = display;
        swap.nwh = reinterpret_cast<void*>(handle);
        const auto deadline = Clock::now() + std::chrono::seconds(3);
        while (Clock::now() < deadline)
        {
            XWindowAttributes area{};
            if (XGetWindowAttributes(display, handle, &area) && area.map_state == IsViewable
                && uint32_t(area.width) == swap.width && uint32_t(area.height) == swap.height)
                return true;
            std::this_thread::sleep_for(std::chrono::milliseconds(10));
        }
        return false;
    }
    bool pump()
    {
        while (XPending(display))
        {
            XEvent event;
            XNextEvent(display, &event);
            if (event.type == DestroyNotify || event.type == UnmapNotify)
                return false;
        }
        return true;
    }
#endif
};

// The pinned default callback saves an uncompressed, top-left BGRA TGA.
// Require the three differently colored regions and a dark clear corner.
static bool checkCapture(const char* path, uint32_t width, uint32_t height)
{
    const Bytes tga = readFile(path);
    if (tga.size() != 18 + 4 * width * height || tga[2] != 2 || tga[16] != 32
        || !(tga[17] & 32) || tga[12] + 256u*tga[13] != width || tga[14] + 256u*tga[15] != height)
        return false;
    const auto pixel = [&](uint32_t x, uint32_t y) {
        return &tga[18 + 4 * ((height*y/4)*width + width*x/4)];
    };
    const auto* red = pixel(1, 3);
    const auto* green = pixel(3, 3);
    const auto* blue = pixel(2, 1);
    const auto* corner = pixel(0, 0);
    std::printf("capture=%s red=%u green=%u blue=%u clear=%u,%u,%u\n",
        path, red[2], green[1], blue[0], corner[2], corner[1], corner[0]);
    return red[2] > 150 && red[1] < 100 && red[0] < 100
        && green[1] > 150 && green[0] < 100 && green[2] < 100
        && blue[0] > 150 && blue[1] < 100 && blue[2] < 100
        && corner[2] < 80 && corner[1] < 80 && corner[0] < 80;
}

static bool matches(const bgfx::Init& request)
{
    const auto& caps = *bgfx::getCaps();
    if (bgfx::getRendererType() != backend || caps.rendererType != backend)
        return false;
    if (request.vendorId == BGFX_PCI_ID_SOFTWARE_RASTERIZER)
    {
        // Vulkan enumerates CPUs under the software ID. At this pin getCaps()
        // reports the original low 16 bits of llvmpipe vendor 0x10005 instead.
        return caps.numGPUs == 1 && caps.gpu[0].vendorId == BGFX_PCI_ID_SOFTWARE_RASTERIZER
            && caps.vendorId == 5 && caps.deviceId == 0;
    }
    return caps.vendorId == request.vendorId && caps.deviceId == request.deviceId;
}

#if BX_PLATFORM_WINDOWS
// Identical PCI IDs can appear more than once. In single-thread mode this is
// also the render thread, where the public interop call is permitted.
static bool onPhysicalOutput(HWND window)
{
    using Microsoft::WRL::ComPtr;
    const auto* native = bgfx::getInternalData();
    if (!native || !native->context)
        return false;
    const auto actual = static_cast<ID3D12Device*>(native->context)->GetAdapterLuid();
    ComPtr<IDXGIFactory1> factory;
    if (FAILED(CreateDXGIFactory1(IID_PPV_ARGS(&factory))))
        return false;
    for (UINT i = 0; ; ++i)
    {
        ComPtr<IDXGIAdapter1> adapter;
        DXGI_ADAPTER_DESC1 desc{};
        if (FAILED(factory->EnumAdapters1(i, &adapter)) || FAILED(adapter->GetDesc1(&desc)))
            return false;
        if (desc.AdapterLuid.LowPart != actual.LowPart || desc.AdapterLuid.HighPart != actual.HighPart)
            continue;
        if (desc.Flags & (DXGI_ADAPTER_FLAG_SOFTWARE | DXGI_ADAPTER_FLAG_REMOTE))
            return false;
        for (UINT j = 0; ; ++j)
        {
            ComPtr<IDXGIOutput> output;
            DXGI_OUTPUT_DESC display{};
            if (FAILED(adapter->EnumOutputs(j, &output)) || FAILED(output->GetDesc(&display)))
                return false;
            if (display.AttachedToDesktop && display.Monitor == MonitorFromWindow(window, MONITOR_DEFAULTTONULL))
            {
                std::printf("d3d12_adapter=%u output=%u window_on_device=1\n", i, j);
                return true;
            }
        }
    }
}
#endif

// Sample process-resident bytes and renderer counters outside the scored workload.
// Driver heap estimates, retained pools and process RSS overlap. Keep them separate.
static long long residentBytes()
{
#if BX_PLATFORM_WINDOWS
    PROCESS_MEMORY_COUNTERS counters{};
    return GetProcessMemoryInfo(GetCurrentProcess(), &counters, sizeof(counters))
        ? static_cast<long long>(counters.WorkingSetSize) : -1;
#else
    long long pages, resident;
    const auto size = sysconf(_SC_PAGESIZE);
    return size > 0 && (std::ifstream("/proc/self/statm") >> pages >> resident) ? resident * size : -1;
#endif
}

static long long privateCommit()
{
#if BX_PLATFORM_WINDOWS
    PROCESS_MEMORY_COUNTERS_EX counters{};
    return GetProcessMemoryInfo(GetCurrentProcess(), reinterpret_cast<PROCESS_MEMORY_COUNTERS*>(&counters),
                                sizeof(counters)) ? static_cast<long long>(counters.PrivateUsage) : -1;
#else
    return -1;
#endif
}

static bool draw(NativeWindow& window, const bgfx::Init& request, bgfx::ProgramHandle program,
                 bgfx::VertexBufferHandle buffer, const char* name)
{
    const auto& swap = request.swapChain;
    bgfx::setViewRect(0, 0, 0, uint16_t(swap.width), uint16_t(swap.height));
    bgfx::setViewClear(0, BGFX_CLEAR_COLOR, 0x18212dff);
    bgfx::setViewTransform(0, nullptr, nullptr);
    long long gpuPeak = -1, rssPeak = residentBytes();
    for (int i = 0; i < 12; ++i)
    {
        if (!window.pump() || !matches(request))
            return false;
        bgfx::setVertexBuffer(0, buffer);
        bgfx::setState(BGFX_STATE_WRITE_RGB | BGFX_STATE_WRITE_A);
        bgfx::submit(0, program);
        if (i == 8)
            bgfx::requestScreenShot(BGFX_INVALID_HANDLE, name);
        bgfx::frame();
        gpuPeak = std::max<long long>(gpuPeak, bgfx::getStats()->gpuMemoryUsed);
        rssPeak = std::max(rssPeak, residentBytes());
    }
    const auto& stats = *bgfx::getStats();
    std::printf("phase=%s width=%u height=%u draws=%u triangles=%u programs=%u "
                "buffers=%u gpu_memory=%lld sampled_gpu_peak=%lld sampled_rss_peak=%lld\n",
                name, stats.width, stats.height,
                stats.numDraw, stats.numPrims[bgfx::Topology::TriList], stats.numPrograms,
                stats.numVertexBuffers, static_cast<long long>(stats.gpuMemoryUsed), gpuPeak, rssPeak);
    return matches(request) && stats.width == swap.width && stats.height == swap.height
        && stats.numDraw == 1;
}

static bool parseId(const char* arg, uint16_t& id)
{
    const auto end = arg + std::strlen(arg);
    const auto result = std::from_chars(arg, end, id, 16);
    return result.ec == std::errc{} && result.ptr == end && id != 0;
}

// This independent lifetime check uses the same triangle as the smoke draw.
// It is never mixed into the timed sample or used as a GPU completion fence.
static bool cycleIndices(NativeWindow& window, const bgfx::Init& request,
                         bgfx::ProgramHandle program, bgfx::VertexBufferHandle buffer,
                         bool extended, bool reuse)
{
    constexpr uint16_t indices[] = {0, 1, 2};
    const auto batch = [&](unsigned count) {
        bgfx::IndexBufferHandle ib = BGFX_INVALID_HANDLE;
        for (unsigned i = 0; i < count; ++i)
        {
            if (!window.pump() || !matches(request))
            {
                if (bgfx::isValid(ib)) bgfx::destroy(ib);
                return false;
            }
            if (!bgfx::isValid(ib))
                ib = bgfx::createIndexBuffer(bgfx::copy(indices, sizeof(indices)));
            if (!bgfx::isValid(ib))
                return false;
            bgfx::setVertexBuffer(0, buffer);
            bgfx::setIndexBuffer(ib);
            bgfx::setState(BGFX_STATE_WRITE_RGB | BGFX_STATE_WRITE_A);
            bgfx::submit(0, program);
            if (!reuse || i + 1 == count)
            {
                bgfx::destroy(ib);
                ib = BGFX_INVALID_HANDLE;
            }
            bgfx::frame();
        }
        const auto& stats = *bgfx::getStats();
        return stats.numDraw == 1 && stats.numPrims[bgfx::Topology::TriList] == 1;
    };
    const auto handles = bgfx::getStats()->numIndexBuffers;
    const unsigned interval = extended ? 1000 : 100;
    if (!batch(extended ? 1000 : 32))
        return false;
    for (unsigned n = 0; n <= 10 * interval; n += interval)
    {
        if (n && !batch(interval))
            return false;
        // Submit ordinary frames until the public handle count settles.
        for (unsigned i = 0; i < 8; ++i)
        {
            bgfx::touch(0);
            bgfx::frame();
        }
        const auto& stats = *bgfx::getStats();
        std::printf("cycles=%u live_indices=%u initial_indices=%u gpu_bytes=%lld "
                    "buffers_bytes=%lld reusable_bytes=%lld rss_bytes=%lld private_commit=%lld\n",
                    n, stats.numIndexBuffers, handles, static_cast<long long>(stats.gpuMemoryUsed),
                    static_cast<long long>(stats.gpuMemoryUsedByType[bgfx::MemoryType::Buffer]),
                    static_cast<long long>(stats.gpuMemoryReusable), residentBytes(), privateCommit());
        if (stats.numIndexBuffers != handles || !matches(request))
            return false;
    }
    return true;
}

int main(int argc, char** argv)
{
    const auto start = Clock::now();
    const bool reuse = argc > 1 && std::strcmp(argv[argc-1], "--reuse") == 0;
    const bool extended = reuse || (argc > 1 && std::strcmp(argv[argc-1], "--churn") == 0);
    const bool cycles = extended || (argc > 1 && std::strcmp(argv[argc-1], "--cycles") == 0);
    if (cycles) --argc;
    bgfx::Init init;
    init.type = backend;
    init.fallback = false;
#if BX_PLATFORM_LINUX
    if (argc == 4 && std::strcmp(argv[3], "--software") == 0)
        init.vendorId = BGFX_PCI_ID_SOFTWARE_RASTERIZER;
    else
#endif
    if (argc != 5 || !parseId(argv[3], init.vendorId) || !parseId(argv[4], init.deviceId)
        || init.vendorId == BGFX_PCI_ID_SOFTWARE_RASTERIZER || init.vendorId == BGFX_PCI_ID_MICROSOFT)
    {
        std::fprintf(stderr, "usage: m0-consumer vs.bin fs.bin <vendor-hex> <device-hex> "
                             "[--cycles|--churn|--reuse] (or --software in place of IDs for Linux llvmpipe)\n");
        return 2;
    }

    const Bytes vs = readFile(argv[1]), fs = readFile(argv[2]);
    if (!checkStage(vs, 'V') || !checkStage(fs, 'F')
        || std::memcmp(vs.data() + 8, fs.data() + 4, 4) != 0)
    {
        std::fprintf(stderr, "Missing, invalid or mismatched shader pair (expected v14 VSH/FSH).\n");
        return 3;
    }
    for (const char* path : {"loaded-vs.bin", "loaded-fs.bin", "before.tga", "after.tga"})
        if (std::filesystem::exists(path))
            return std::fprintf(stderr, "Use a fresh output directory.\n"), 4;
    if (!saveLoaded("loaded-vs.bin", vs) || !saveLoaded("loaded-fs.bin", fs))
        return 4;

    bgfx::RendererType::Enum list[bgfx::RendererType::Count];
    const auto count = bgfx::getSupportedRenderers(bgfx::RendererType::Count, list);
    if (std::find(list, list + count, backend) == list + count)
        return std::fprintf(stderr, "Required renderer was not compiled.\n"), 5;
    NativeWindow window;
    init.swapChain.width = 640;
    init.swapChain.height = 360;
    if (!window.setSize(init.swapChain))
        return std::fprintf(stderr, "Cannot create the initial drawable.\n"), 6;
    // Keep native window handling and bgfx rendering on the same thread.
    bgfx::renderFrame();
    if (!bgfx::init(init))
        return std::fprintf(stderr, "Required renderer failed to initialize.\n"), 7;
    const auto& caps = *bgfx::getCaps();
    std::printf("api=%u renderer=%s vendor=%04x device=%04x fallback=0 software=%d "
                "caps=%016llx max_texture=%u bgra8=%08x origin_bottom_left=%d "
                "homogeneous_depth=%d startup_ms=%.3f\n", BGFX_API_VERSION,
                bgfx::getRendererName(caps.rendererType), caps.vendorId, caps.deviceId,
                init.vendorId == BGFX_PCI_ID_SOFTWARE_RASTERIZER,
                static_cast<unsigned long long>(caps.supported), caps.limits.maxTextureSize,
                caps.formats[bgfx::TextureFormat::BGRA8], caps.originBottomLeft,
                caps.homogeneousDepth, std::chrono::duration<double, std::milli>(Clock::now() - start).count());
    if (!matches(init)
#if BX_PLATFORM_WINDOWS
        || !onPhysicalOutput(window.handle)
#endif
    )
    {
        bgfx::shutdown();
        return std::fprintf(stderr, "Unexpected renderer or adapter.\n"), 8;
    }

    struct Vertex { float x, y, z; uint8_t r, g, b, a; };
    constexpr Vertex vertices[] = {
        {-0.75f, -0.75f, 0.5f, 255,   0,   0, 255},
        { 0.75f, -0.75f, 0.5f,   0, 255,   0, 255},
        { 0.00f,  0.75f, 0.5f,   0,   0, 255, 255},
    };
    bgfx::VertexLayout layout;
    layout.begin(backend).add(bgfx::Attrib::Position, 3, bgfx::AttribType::Float)
          .add(bgfx::Attrib::Color0, 4, bgfx::AttribType::Uint8, true).end();
    const auto buffer = bgfx::createVertexBuffer(bgfx::copy(vertices, sizeof(vertices)), layout);
    const auto vertex = bgfx::createShader(bgfx::copy(vs.data(), uint32_t(vs.size())));
    const auto fragment = bgfx::createShader(bgfx::copy(fs.data(), uint32_t(fs.size())));
    bgfx::ProgramHandle program = BGFX_INVALID_HANDLE;
    if (bgfx::isValid(vertex) && bgfx::isValid(fragment))
        program = bgfx::createProgram(vertex, fragment);
    if (bgfx::isValid(vertex)) bgfx::destroy(vertex);
    if (bgfx::isValid(fragment)) bgfx::destroy(fragment);
    bool ok = bgfx::isValid(buffer) && bgfx::isValid(program)
           && draw(window, init, program, buffer, "before");
    init.swapChain.width = 800;
    init.swapChain.height = 480;
    ok = ok && window.setSize(init.swapChain);
    if (ok)
    {
        bgfx::reset(init.reset, &init.swapChain);
        ok = draw(window, init, program, buffer, "after");
    }
    if (ok && cycles)
        ok = cycleIndices(window, init, program, buffer, extended, reuse);
    if (bgfx::isValid(program)) bgfx::destroy(program);
    if (bgfx::isValid(buffer)) bgfx::destroy(buffer);
    bgfx::shutdown();
    if (!ok || !checkCapture("before.tga", 640, 360) || !checkCapture("after.tga", 800, 480))
        return std::fprintf(stderr, "Draw, resize or capture validation failed.\n"), 9;
    std::puts("verified_captures=2 shutdown=clean");
    return 0;
}
