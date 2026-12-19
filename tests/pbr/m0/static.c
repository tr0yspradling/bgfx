/* M0 C99 caller. Only the public headers and one implementation may be linked. */
#include <bgfx/c99/bgfx.h>
#include <stdio.h>
#include <string.h>

#if defined(__cplusplus)
# error Compile this probe as C
#endif
#if BGFX_API_VERSION != 178
# error Re-audit the interface before moving the baseline
#endif

int main(void)
{
    bgfx_renderer_type_t types[BGFX_RENDERER_TYPE_COUNT];
    bgfx_interface_vtbl_t* api = bgfx_get_interface(178);
    bgfx_init_t init;
    unsigned i, count;
    int found = 0;
#if defined(_WIN32)
    const bgfx_renderer_type_t target = BGFX_RENDERER_TYPE_DIRECT3D12;
#else
    const bgfx_renderer_type_t target = BGFX_RENDERER_TYPE_VULKAN;
#endif
    if (!api || bgfx_get_interface(177) || bgfx_get_interface(179))
        return 1;
    if (api->init != bgfx_init || api->frame != bgfx_frame || api->shutdown != bgfx_shutdown)
        return 2;
    api->init_ctor(&init);
    if (init.type != BGFX_RENDERER_TYPE_COUNT)
        return 3;
    count = api->get_supported_renderers(BGFX_RENDERER_TYPE_COUNT, types);
    if (!count || count > BGFX_RENDERER_TYPE_COUNT)
        return 4;
    for (i = 0; i < count; ++i)
    {
        const char* name = api->get_renderer_name(types[i]);
        if (!name || strcmp(name, bgfx_get_renderer_name(types[i])) != 0)
            return 5;
        puts(name);
        found |= (types[i] == target);
    }
    if (!found)
        return 6;
    puts("C ABI OK: API 178 accepted, 177 and 179 rejected. Compiled backends only.");
    return 0;
}
