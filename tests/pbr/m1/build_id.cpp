// The same object must link against either library except for the PBR query.
#include <bgfx/pbr.h>
#include <bgfx/c99/bgfx.h>

#include <cstddef>
#include <cstdio>
#include <cstring>
#include <type_traits>

static int checkPackage(const bgfx::pbr::BuildInfo& info, int argc, char** argv)
{
    if (info.queryVersion != 1 || info.structSize != sizeof(info))
    {
        std::puts("unsupported build info layout");
        return 6;
    }
    if (argc != 4 || !*argv[1] || !info.buildId || !*info.buildId)
    {
        std::puts("missing build ID");
        return 2;
    }
    if (std::strcmp(info.buildId, argv[1]) != 0)
    {
        std::puts("build ID mismatch");
        return 3;
    }
    if (!info.forkCommit || !*info.forkCommit || std::strcmp(info.forkCommit, argv[2]) != 0)
    {
        std::puts("fork commit mismatch");
        return 4;
    }
    char compatibility[128];
    const int length = std::snprintf(compatibility, sizeof(compatibility),
        "pbr-%u/bgfx-%u/shader-%u/environment-%u/asset-%u", info.packageCompatibility,
        info.bgfxApi, info.shaderBinary, info.environmentSchema, info.assetSchema);
    if (length < 0 || size_t(length) >= sizeof(compatibility)
    ||  info.packageCompatibility != bgfx::pbr::kInterfaceRevision
    ||  info.bgfxApi != BGFX_API_VERSION || std::strcmp(compatibility, argv[3]) != 0)
    {
        std::puts("package compatibility mismatch");
        return 5;
    }
    std::printf("%s %s %s\n", info.buildId, info.forkCommit, compatibility);
    return 0;
}

int main(int argc, char** argv)
{
    using namespace bgfx::pbr;
    static_assert(std::is_same_v<decltype(getBuildInfo()), const BuildInfo&>);
    static_assert(offsetof(BuildInfo, queryVersion) == 0 && offsetof(BuildInfo, structSize) == 4);
    if (!bgfx_get_interface(BGFX_API_VERSION))
    {
        return 1;
    }

    // Exercise the consumer with only a valid prefix and no usable payload.
    if (argc == 2 && std::strcmp(argv[1], "--unknown-layout") == 0)
    {
        BuildInfo unknown{};
        unknown.queryVersion = 2;
        unknown.structSize = sizeof(unknown);
        return checkPackage(unknown, argc, argv);
    }
    if (argc == 2 && std::strcmp(argv[1], "--short-layout") == 0)
    {
        BuildInfo truncated{};
        truncated.queryVersion = 1;
        truncated.structSize = offsetof(BuildInfo, buildId);
        return checkPackage(truncated, argc, argv);
    }
    return checkPackage(getBuildInfo(), argc, argv);
}
