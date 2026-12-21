// Exports raw float levels and samples at independently specified positions.
#include "../../../tools/pbr-bake/cube.h"
#include <cstdio>
#include <cstdlib>

using namespace pbr_bake;
int main(int argc,char** argv)
{
    if (argc!=4)
        return 2;
    const unsigned size=unsigned(std::strtoul(argv[2],nullptr,10));
    std::string message;
    Cube cube;
    Panorama p;
    if (!loadPanorama(argv[1],"linear-srgb",1,p,message) || !buildCube(p,size,cube,message))
    {
        std::fprintf(stderr,"%s\n",message.c_str());
        return 3;
    }
    FILE* output=std::fopen(argv[3],"wbx");
    if (!output)
        return 4;
    static_assert(sizeof(Pixel)==12);
    for (const CubeLevel& level:cube.levels)
        if (std::fwrite(level.pixels.data(),sizeof(Pixel),level.pixels.size(),output)!=level.pixels.size())
            return 5;
    if (std::fclose(output))
        return 6;

    Vec3 v;
    double lod;
    while (std::scanf("%lf %lf %lf %lf",&lod,&v.x,&v.y,&v.z)==4)
    {
        const auto color=sample(cube,v,lod);
        const auto incident=lookup(p,unit(v));
        std::printf("%.17g %.17g %.17g %.17g %.17g %.17g\n",
                    color.x,color.y,color.z,incident.x,incident.y,incident.z);
    }
    return std::feof(stdin)?0:7;
}
