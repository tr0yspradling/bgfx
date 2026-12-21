#include <bgfx/pbr.h>

#include <cstdio>

int main()
{
    const bgfx::pbr::BuildInfo& info = bgfx::pbr::getBuildInfo();
    if (1 != info.queryVersion || sizeof(info) != info.structSize
    || bgfx::pbr::kInterfaceRevision != info.packageCompatibility
    || BGFX_API_VERSION != info.bgfxApi || 14 != info.shaderBinary)
    {
        return 1;
    }
    std::printf("query=%u size=%u api=%u shader=%u compatibility=%u\n",
                info.queryVersion, info.structSize, info.bgfxApi,
                info.shaderBinary, info.packageCompatibility);
    return 0;
}
