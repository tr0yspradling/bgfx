#include <bgfx/bgfx.h>
#include <bgfx/c99/bgfx.h>

#include <cstdio>

int main()
{
    const bgfx_interface_vtbl_t* current = bgfx_get_interface(BGFX_API_VERSION);
    const bgfx_interface_vtbl_t* invalid = bgfx_get_interface(BGFX_API_VERSION + 1);
    bgfx::RendererType::Enum renderers[bgfx::RendererType::Count] = {};
    const uint8_t count = bgfx::getSupportedRenderers(bgfx::RendererType::Count, renderers);
    if (nullptr == current || nullptr != invalid || 0 == count)
    {
        return 1;
    }
    std::printf("API %u, %u compiled renderers, invalid version rejected\n",
                BGFX_API_VERSION, unsigned(count));
    return 0;
}
