// CPU-only link check. Renderer enumeration does not establish device support.
#include <bgfx/bgfx.h>
#include <bgfx/c99/bgfx.h>
#include <cstdio>

int main()
{
    static_assert(BGFX_API_VERSION == 178);
    const auto* api = bgfx_get_interface(BGFX_API_VERSION);
    if (!api || !api->get_supported_renderers || bgfx_get_interface(BGFX_API_VERSION + 1))
        return 1;

    const auto count = bgfx::getSupportedRenderers(0, nullptr);
    if (!count || count != api->get_supported_renderers(0, nullptr))
        return 2;

    std::printf("API %u, %u compiled renderers, invalid version rejected\n",
                unsigned(BGFX_API_VERSION), unsigned(count));
    return 0;
}
