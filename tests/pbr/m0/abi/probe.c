/* Public-header-only C99 consumer. No static bgfx library on the link line. */
#include <bgfx/c99/bgfx.h>
#include <stdio.h>
#include <string.h>

#if defined(__cplusplus) || BGFX_API_VERSION != 178
# error "This probe is for the M0 C API at version 178"
#endif

#ifdef _WIN32
# define WIN32_LEAN_AND_MEAN
# include <windows.h>
typedef HMODULE Library;
typedef FARPROC Address;
# define symbol GetProcAddress
#else
# include <dlfcn.h>
typedef void* Library;
typedef void* Address;
# define symbol dlsym
#endif

#define REQUIRE(expr) do { if (!(expr)) { \
    fprintf(stderr, "ABI check failed at line %d: %s\n", __LINE__, #expr); \
    return 1; \
} } while (0)

static int probe(Library library)
{
    PFN_BGFX_GET_INTERFACE get_interface;
    const bgfx_interface_vtbl_t* api;
    bgfx_init_t init;
    bgfx_vertex_layout_t layout;
    bgfx_renderer_type_t renderers[BGFX_RENDERER_TYPE_COUNT];
    unsigned slots = 0;
    unsigned i, count;
    Address address = symbol(library, "bgfx_get_interface");

    /* Both target ABIs use same-sized code addresses. Avoid C99 pointer casts. */
    REQUIRE(address && sizeof(address) == sizeof(get_interface));
    memcpy(&get_interface, &address, sizeof(get_interface));
    REQUIRE(get_interface(177) == NULL);
    api = get_interface(178);
    REQUIRE(api != NULL);
    REQUIRE(get_interface(179) == NULL);
    REQUIRE(get_interface(178) == api);
    puts("accepted=178 rejected=177,179");

    /* Match every generated table field to the corresponding dynamic export. */
#define CHECK_SLOT(name) do { \
    address = symbol(library, "bgfx_" #name); \
    REQUIRE(address && sizeof(address) == sizeof(api->name)); \
    REQUIRE(memcmp(&address, &api->name, sizeof(address)) == 0); \
    ++slots; \
} while (0)
#include "slots.inc"
#undef CHECK_SLOT
    REQUIRE(slots == BGFX_FUNCTION_ID_COUNT);

    memset(&init, 0xa5, sizeof(init));
    api->init_ctor(&init);
    REQUIRE(init.type == BGFX_RENDERER_TYPE_COUNT && init.fallback);
    REQUIRE(init.swapChain.width == 1280 && init.swapChain.height == 720);
    REQUIRE(init.swapChain.formatColor == BGFX_TEXTURE_FORMAT_BGRA8);
    REQUIRE(init.swapChain.formatDepthStencil == BGFX_TEXTURE_FORMAT_D24S8);
    REQUIRE(init.callback == NULL && init.allocator == NULL);

    count = api->get_supported_renderers(BGFX_RENDERER_TYPE_COUNT, renderers);
    REQUIRE(count > 0 && count <= BGFX_RENDERER_TYPE_COUNT);
    REQUIRE(count == api->get_supported_renderers(0, NULL));
    for (i = 0; i < count; ++i) {
        const char* name;
        REQUIRE((unsigned)renderers[i] < BGFX_RENDERER_TYPE_COUNT);
        name = api->get_renderer_name(renderers[i]);
        REQUIRE(name && *name);
        printf("compiled_renderer=%s\n", name);
    }

    REQUIRE(api->vertex_layout_begin(&layout, renderers[0]) == &layout);
    api->vertex_layout_add(&layout, BGFX_ATTRIB_POSITION, 3, BGFX_ATTRIB_TYPE_FLOAT, false, false);
    api->vertex_layout_add(&layout, BGFX_ATTRIB_COLOR0, 4, BGFX_ATTRIB_TYPE_UINT8, true, false);
    api->vertex_layout_end(&layout);
    REQUIRE(api->vertex_layout_get_offset(&layout, BGFX_ATTRIB_COLOR0) == 12);
    REQUIRE(api->vertex_layout_get_stride(&layout) == 16);
    REQUIRE(api->vertex_layout_get_size(&layout, 3) == 48);
    printf("slots=%u table_bytes=%u init_bytes=%u vertex_stride=16\n",
           slots, (unsigned)sizeof(*api), (unsigned)sizeof(init));
    return 0;
}

#ifdef _WIN32
int wmain(int argc, wchar_t** argv)
{
    Library lib;
    int result;
    if (argc != 2) return 2;
    lib = LoadLibraryExW(argv[1], NULL, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!lib) {
        fprintf(stderr, "LoadLibraryExW failed: %lu\n", GetLastError());
        return 3;
    }
    result = probe(lib);
    REQUIRE(FreeLibrary(lib));
    return result;
}
#else
int main(int argc, char** argv)
{
    Library lib;
    int result;
    if (argc != 2 || argv[1][0] != '/') return 2;
    lib = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!lib) {
        fprintf(stderr, "dlopen failed: %s\n", dlerror());
        return 3;
    }
    result = probe(lib);
    REQUIRE(dlclose(lib) == 0);
    return result;
}
#endif
