// Included only in the isolated M0 copy of example 17.
#pragma once
#include <cstdio>
#include <cstdlib>
#include <bx/commandline.h>
#if BX_PLATFORM_WINDOWS
# ifndef NOMINMAX
#  define NOMINMAX
# endif
# include <windows.h>
# include <psapi.h>
#elif BX_PLATFORM_LINUX
# include <X11/Xlib.h>
# include <sys/resource.h>
#else
# error The M0 benchmark is restricted to Windows and Linux desktops.
#endif

namespace m0
{
#if BX_PLATFORM_WINDOWS
	// The entry library creates the HWND before calling AppI::init.
	struct PixelCoordinates { PixelCoordinates() { SetProcessDPIAware(); } };
	static PixelCoordinates s_pixels;
	constexpr auto kBackend = bgfx::RendererType::Direct3D12;
#else
	constexpr auto kBackend = bgfx::RendererType::Vulkan;
#endif

	inline int64_t peakRss()
	{
#if BX_PLATFORM_WINDOWS
		PROCESS_MEMORY_COUNTERS p{};
		return GetProcessMemoryInfo(GetCurrentProcess(), &p, sizeof(p))
			? int64_t(p.PeakWorkingSetSize) : -1;
#else
		struct rusage usage{};
		return getrusage(RUSAGE_SELF, &usage) == 0 ? int64_t(usage.ru_maxrss) * 1024 : -1;
#endif
	}

	struct Measurement
	{
		// The worker writes its own slot before bgfx::end. At this pin frame()
		// waits for all encoders. Read the slots only after it returns.
		int64_t workerDone[6]{};
		int64_t hz = bx::getHPFrequency();
		int64_t start = 0, initialized = 0, first = 0, current = 0;
		int64_t cadenceStart = 0, soakStart = 0, lastSaved = 0;
		int64_t dispatchTick = 0, gpuAtStart = -1;
		uint32_t step = 0, width = 0, reset = 0, vendor = 0, device = 0;
		uint32_t workers = 0, warm = 0, samples = 0, seconds = 0;
		uint32_t firstId = 0, previousId = 0, used = 0, settling = 0, stable = 0;
		uint32_t actualVendor = 0, actualDevice = 0;
		const char* actualRenderer = nullptr;
		static constexpr uint32_t drain = 32;
		static constexpr auto backend = kBackend;
		bool complete = false;

		// Timed frames use preallocated memory only. Keep GPU IDs independent
		// from the CPU stats slot because queries complete asynchronously.
		struct Row
		{
			int64_t step, frame, begin, dispatch, submitted, beforeFrame, boundary;
			int64_t cpuHz, renderBegin, renderEnd, waitRender, waitSubmit;
			int64_t gpuId, gpuHz, gpuBegin, gpuEnd, gpuBytes, gpuBudget;
			int64_t width, height, draws, triangles, programs, textures, shaders;
			int64_t vertices, indices, uniforms, framebuffers, layouts;
		};
		Row* rows = nullptr;
		Row observation{};

		static void require(bool ok, const char* reason)
		{
			if (!ok)
			{
				std::fprintf(stderr, "M0 benchmark failed: %s\n", reason);
				std::exit(EXIT_FAILURE);
			}
		}

		void configure(int argc, const char* const* argv)
		{
			start = bx::getHPCounter();
			bx::CommandLine args(argc, argv);
			require(args.hasArg(width, 0, "width") && (width == 2560 || width == 3440)
				&& args.hasArg(vendor, 0, "vendor") && vendor > 1 && vendor <= UINT16_MAX
				&& vendor != BGFX_PCI_ID_MICROSOFT
				&& args.hasArg(device, 0, "device") && device > 0 && device <= UINT16_MAX
				&& args.hasArg(warm, 0, "warmup") && warm >= 4 && warm <= 10000
				&& args.hasArg(samples, 0, "samples") && samples > 0 && samples <= 1000000
				&& args.hasArg(seconds, 0, "soak-seconds") && seconds <= 86400
				&& !BX_ENABLED(BX_CONFIG_DEBUG), "invalid arguments or debug build");
			reset = args.hasArg("paced") ? BGFX_RESET_VSYNC : BGFX_RESET_NONE;
			rows = new Row[seconds ? seconds + 4 : warm + samples + drain]{};
			bgfx::RendererType::Enum choices[bgfx::RendererType::Count];
			uint8_t n = bgfx::getSupportedRenderers(BX_COUNTOF(choices), choices);
			bool available = false;
			for (uint8_t i = 0; i < n; ++i)
				available |= choices[i] == backend;
			require(available, "requested backend unavailable");
#if BX_PLATFORM_WINDOWS
			// In this entry implementation this toggles only the example's
			// window decorations. A title bar can constrain a 1440px client.
			entry::toggleFullscreen(entry::kDefaultWindowHandle);
#else
			entry::setWindowSize(entry::kDefaultWindowHandle, width, 1440);
#endif
		}

		void verifyDevice() const
		{
			const auto& c = *bgfx::getCaps();
			require(bgfx::getRendererType() == backend && c.rendererType == backend
				&& c.vendorId == vendor && c.deviceId == device
				&& (c.supported & BGFX_CAPS_RENDERER_MULTITHREADED) != 0
				&& c.limits.maxDrawCalls >= 64001, "backend, adapter, threading or draw capacity");
		}

		void initialize(const bgfx::Init& init)
		{
			require(bgfx::init(init), "bgfx::init");
			initialized = bx::getHPCounter();
			verifyDevice();
			actualVendor = bgfx::getCaps()->vendorId;
			actualDevice = bgfx::getCaps()->deviceId;
			actualRenderer = bgfx::getRendererName(bgfx::getRendererType());
		}

#if BX_PLATFORM_WINDOWS
		bool placeWindow() const
		{
			const HWND hwnd = static_cast<HWND>(entry::getNativeWindowHandle(entry::kDefaultWindowHandle));
			if (!(GetWindowLongPtrW(hwnd, GWL_STYLE) & WS_POPUP))
				return false; // The entry thread has not processed the request yet.
			MONITORINFO monitor{};
			monitor.cbSize = sizeof(monitor);
			RECT client{};
			require(GetMonitorInfoW(MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST), &monitor)
				&& GetClientRect(hwnd, &client), "monitor geometry unavailable");
			const RECT& screen = monitor.rcMonitor;
			const int dx = screen.right - screen.left - int(width);
			const int dy = screen.bottom - screen.top - 1440;
			require(dx >= 0 && dy >= 0, "display too small for native drawable");
			if (uint32_t(client.right) == width && client.bottom == 1440)
				return true;
			// The window owner can be waiting for our next frame. Never
			// synchronously send it a resize or change the desktop mode.
			require(SetWindowPos(hwnd, nullptr, screen.left + dx / 2, screen.top + dy / 2,
				int(width), 1440, SWP_ASYNCWINDOWPOS | SWP_NOACTIVATE | SWP_NOZORDER) != 0,
				"could not queue native window size");
			return false;
		}
#endif

		void verifyDrawable() const
		{
			void* handle = entry::getNativeWindowHandle(entry::kDefaultWindowHandle);
#if BX_PLATFORM_WINDOWS
			RECT r{};
			const HWND hwnd = static_cast<HWND>(handle);
			require(IsProcessDPIAware() && IsWindowVisible(hwnd) && !IsIconic(hwnd)
				&& GetClientRect(hwnd, &r) && uint32_t(r.right - r.left) == width
				&& (r.bottom - r.top) == 1440, "native client dimensions or window state");
#else
			XWindowAttributes a{};
			require(XGetWindowAttributes(static_cast<Display*>(entry::getNativeDisplayHandle()),
				Window(uintptr_t(handle)), &a) && a.map_state == IsViewable
				&& uint32_t(a.width) == width && a.height == 1440, "native X11 drawable");
#endif
		}

		bool ready(uint32_t w, uint32_t h, uint32_t debug, uint32_t flags)
		{
			verifyDevice();
			const auto& s = *bgfx::getStats();
			require(debug == 0 && flags == reset, "debug or reset flags changed");
			bool matched = w == width && h == 1440 && s.width == width && s.height == 1440;
#if BX_PLATFORM_WINDOWS
			if (step == 0)
				matched = placeWindow() && matched;
#endif
			// Allow the new size to pass both frame slots before warming.
			stable = matched ? stable + 1 : 0;
			return stable >= 3;
		}

		bool waitForWindow()
		{
			require(step == 0 && ++settling < 120, "window or backbuffer size changed");
			bgfx::frame();
			return true;
		}

		void begin(int64_t tick, uint32_t threads)
		{
			if (step == 0)
			{
				verifyDrawable();
				workers = threads;
				cadenceStart = tick;
			}
			require(threads == workers && workers == 3, "expected three submitting workers");
			const auto& s = *bgfx::getStats();
			if (step == warm)
			{
				soakStart = tick;
				gpuAtStart = s.gpuMemoryUsed;
			}
			// src/bgfx.cpp swaps render/submit, then starts the next frame.
			// A pre-frame snapshot contains render counters for current ID - 2.
			if (step >= warm)
			{
				require(s.numPrims[bgfx::Topology::TriList] == 768000,
					"not all 64,000 indexed cube draws reached the renderer");
				require(s.numDraw == 64001 || s.numDraw == 64000, "unexpected number of draws");
			}
			observation = {
				step, 0, tick, 0, 0, 0, 0,
				s.cpuTimerFreq, s.cpuTimeBegin, s.cpuTimeEnd, s.waitRender, s.waitSubmit,
				s.gpuFrameNum, s.gpuTimerFreq, s.gpuTimeBegin, s.gpuTimeEnd, s.gpuMemoryUsed,
				s.gpuMemoryMax, s.width, s.height, s.numDraw, s.numPrims[bgfx::Topology::TriList],
				s.numPrograms, s.numTextures, s.numShaders, s.numVertexBuffers, s.numIndexBuffers,
				s.numUniforms, s.numFrameBuffers, s.numVertexLayouts
			};
		}

		void dispatch()
		{
			dispatchTick = bx::getHPCounter();
		}

		bool advance()
		{
			observation.beforeFrame = bx::getHPCounter();
			const uint32_t id = bgfx::frame();
			current = bx::getHPCounter();
			if (step == 0)
			{
				firstId = id;
				first = current;
			}
			require(id == firstId + step, "non-consecutive frame IDs");
			previousId = id;
			observation.frame = id;
			observation.dispatch = dispatchTick;
			observation.boundary = current;
			for (uint32_t i = 1; i <= workers; ++i)
			{
				require(workerDone[i] >= dispatchTick && workerDone[i] <= current, "missing worker");
				observation.submitted = bx::max(observation.submitted, workerDone[i]);
			}

			if (seconds == 0)
			{
				rows[used++] = observation;
				complete = step + 1 == warm + samples + drain;
			}
			else if (step >= warm)
			{
				complete = current - soakStart >= int64_t(seconds) * hz;
				if (lastSaved == 0 || current - lastSaved >= hz || complete)
				{
					rows[used++] = observation;
					lastSaved = current;
				}
			}
			++step;
			if (reset && !complete)
			{
				// Keep deliberate pacing outside measured prep and submit.
				const int64_t deadline = cadenceStart + int64_t(step) * hz / 60;
				if (deadline > current + hz / 500)
					bx::sleep(uint32_t((deadline - current) * 1000 / hz) - 1);
				while (bx::getHPCounter() < deadline)
					bx::yield();
			}
			return !complete;
		}

		void verifyFinal() const
		{
			verifyDevice();
			verifyDrawable();
			const auto& s = *bgfx::getStats();
			require(complete && s.width == width && s.height == 1440, "incomplete run or wrong final size");
		}

		int write()
		{
			FILE* output = std::fopen("observations.csv", "wb");
			require(output != nullptr, "cannot write raw observations");
			std::fputs("step,frame,begin,dispatch,submitted,before_frame,boundary,"
				"cpu_hz,render_begin,render_end,wait_render,wait_submit,"
				"gpu_id,gpu_hz,gpu_begin,gpu_end,gpu_bytes,gpu_budget,"
				"width,height,draws,triangles,programs,textures,shaders,"
				"vertex_buffers,index_buffers,uniforms,framebuffers,layouts\n", output);
			for (uint32_t i = 0; i < used; ++i)
			{
				const auto& r = rows[i];
				const int64_t data[] = {
					r.step, r.frame, r.begin, r.dispatch, r.submitted, r.beforeFrame, r.boundary,
					r.cpuHz, r.renderBegin, r.renderEnd, r.waitRender, r.waitSubmit,
					r.gpuId, r.gpuHz, r.gpuBegin, r.gpuEnd, r.gpuBytes, r.gpuBudget,
					r.width, r.height, r.draws, r.triangles, r.programs, r.textures, r.shaders,
					r.vertices, r.indices, r.uniforms, r.framebuffers, r.layouts
				};
				for (uint32_t k = 0; k < BX_COUNTOF(data); ++k)
					std::fprintf(output, "%s%lld", k ? "," : "", static_cast<long long>(data[k]));
				std::fputc('\n', output);
			}
			require(!std::ferror(output) && std::fclose(output) == 0, "incomplete raw observations");
			output = std::fopen("device.json", "wb");
			require(output != nullptr, "cannot write device record");
			std::fprintf(output,
				"{\"renderer\":\"%s\",\"vendor\":%u,\"device\":%u,\"width\":%u,\"height\":1440,"
				"\"reset\":%u,\"workers\":%u,\"warmup\":%u,\"samples\":%u,\"drain\":%u,"
				"\"soak_seconds\":%u,\"frequency\":%lld,\"init_ticks\":%lld,\"first_frame_ticks\":%lld,"
				"\"settle_frames\":%u,\"first_id\":%u,\"last_id\":%u,\"soak_ticks\":%lld,"
				"\"peak_rss_bytes\":%lld,\"gpu_bytes_after_warmup\":%lld}\n",
				actualRenderer, actualVendor, actualDevice, width, reset, workers, warm, samples,
				drain, seconds, static_cast<long long>(hz), static_cast<long long>(initialized-start),
				static_cast<long long>(first-start), settling, firstId, previousId,
				static_cast<long long>(current-soakStart), static_cast<long long>(peakRss()),
				static_cast<long long>(gpuAtStart));
			require(!std::ferror(output) && std::fclose(output) == 0, "incomplete device record");
			delete[] rows;
			return 0;
		}
	};
} // namespace m0
