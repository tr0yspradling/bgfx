// BASE-01. Query the physical target and its attached desktop. No swap chain is created.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_6.h>
#include <wrl/client.h>
#include <charconv>
#include <cstdio>
#include <cstring>

using Microsoft::WRL::ComPtr;

static bool pciId(const char* text, UINT& value)
{
    const auto end = text + std::strlen(text);
    const auto parsed = std::from_chars(text, end, value, 16);
    return parsed.ec == std::errc{} && parsed.ptr == end && value > 0 && value <= 0xffff;
}

int main(int argc, char** argv)
{
    UINT vendor, device;
    if (argc != 3 || !pciId(argv[1], vendor) || !pciId(argv[2], device))
        return 1;
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    ComPtr<IDXGIFactory1> factory;
    if (FAILED(CreateDXGIFactory1(IID_PPV_ARGS(&factory))))
        return 2;
    bool found = false;
    LUID selected{};
    unsigned matches = 0;
    for (UINT i = 0; ; ++i)
    {
        ComPtr<IDXGIAdapter1> adapter;
        const HRESULT hr = factory->EnumAdapters1(i, &adapter);
        if (hr == DXGI_ERROR_NOT_FOUND)
            break;
        DXGI_ADAPTER_DESC1 desc{};
        if (FAILED(hr) || FAILED(adapter->GetDesc1(&desc)))
            return 3;
        if (desc.VendorId != vendor || desc.DeviceId != device)
            continue;
        // The pinned dxgi.cpp chooses the first matching PCI pair. A second
        // enumerated entry can be an alias. Compare locally without saving IDs.
        const bool first = matches++ == 0;
        if (first)
            selected = desc.AdapterLuid;
        const bool same = selected.LowPart == desc.AdapterLuid.LowPart &&
                          selected.HighPart == desc.AdapterLuid.HighPart;
        std::printf("adapter=%u first_match=%d same_luid_as_first=%d flags=%u\n", i, first, same, desc.Flags);
        if (first && (desc.Flags & (DXGI_ADAPTER_FLAG_SOFTWARE | DXGI_ADAPTER_FLAG_REMOTE)))
            return 4;
        if (!first)
            continue;
        ComPtr<ID3D12Device> gpu;
        if (FAILED(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&gpu))))
            return 5;
        const D3D_FEATURE_LEVEL levels[] = {D3D_FEATURE_LEVEL_12_2, D3D_FEATURE_LEVEL_12_1,
            D3D_FEATURE_LEVEL_12_0, D3D_FEATURE_LEVEL_11_1, D3D_FEATURE_LEVEL_11_0};
        D3D12_FEATURE_DATA_FEATURE_LEVELS caps{_countof(levels), levels, D3D_FEATURE_LEVEL_11_0};
        D3D12_FEATURE_DATA_SHADER_MODEL shader{D3D_SHADER_MODEL_6_0};
        if (FAILED(gpu->CheckFeatureSupport(D3D12_FEATURE_FEATURE_LEVELS, &caps, sizeof(caps))) ||
            FAILED(gpu->CheckFeatureSupport(D3D12_FEATURE_SHADER_MODEL, &shader, sizeof(shader))) ||
            shader.HighestShaderModel < D3D_SHADER_MODEL_6_0)
            return 6;
        const auto actual = gpu->GetAdapterLuid();
        if (actual.LowPart != selected.LowPart || actual.HighPart != selected.HighPart)
            return 9;
        std::printf("Direct3D12 vendor=%04x device=%04x name=%ls flags=%u dedicated_bytes=%zu "
                    "feature_level=%04x shader_model_6_0=1 system_dpi=%u\n",
                    vendor, device, desc.Description, desc.Flags, desc.DedicatedVideoMemory,
                    caps.MaxSupportedFeatureLevel, GetDpiForSystem());
        for (UINT j = 0; ; ++j)
        {
            ComPtr<IDXGIOutput> output;
            const HRESULT status = adapter->EnumOutputs(j, &output);
            if (status == DXGI_ERROR_NOT_FOUND)
                break;
            ComPtr<IDXGIOutput6> current;
            DXGI_OUTPUT_DESC1 display{};
            if (FAILED(status) || FAILED(output.As(&current)) || FAILED(current->GetDesc1(&display)))
                return 7;
            if (!display.AttachedToDesktop)
                continue;
            const RECT area = display.DesktopCoordinates;
            std::printf("output=%u width=%ld height=%ld bits_per_color=%u color_space=%u\n",
                        j, area.right-area.left, area.bottom-area.top, display.BitsPerColor, display.ColorSpace);
            found = true;
        }
    }
    return found ? 0 : 8;
}
