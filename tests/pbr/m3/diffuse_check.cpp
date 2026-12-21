// ENV-03. Feed the physical source pipeline and export all 6x32x32 incident integrals.
#include "../../../tools/pbr-bake/diffuse.h"
#include "cosine_candidate.inl"
#include <cstdlib>
#include <cstdio>

using namespace pbr_bake;
int main(int argc,char** argv)
{
    if (argc!=7)
        return 2;
    const unsigned edge=unsigned(std::atoi(argv[2])),samples=unsigned(std::atoi(argv[3]));
    const auto workers=unsigned(std::atoi(argv[4]));
    std::string error;
    Panorama pano;
    Cube source;
    CubeLevel diffuse;
    if (!loadPanorama(argv[1],"linear-srgb",std::atof(argv[5]),pano,error)
    ||  !buildCube(pano,edge,source,error) || !(samples ? bakeCosine(source,samples,workers,diffuse,error)
                  : bakeDiffuse(source,workers,diffuse,error)))
    {
        std::fprintf(stderr,"%s\n",error.c_str());
        return 3;
    }
    if (diffuse.size!=32 || diffuse.pixels.size()!=6144)
        return 4;
    const auto old=diffuse.pixels.data();
    if (bakeDiffuse(Cube{},workers,diffuse,error) || error.empty()
    ||  bakeDiffuse(source,0,diffuse,error) || error.empty()
    ||  bakeCosine(source,0,workers,diffuse,error) || error.empty()
    ||  bakeCosine(source,1025,workers,diffuse,error) || error.empty()
    ||  diffuse.pixels.data()!=old)
        return 5;
    FILE* file=std::fopen(argv[6],"wbx");
    if (!file || std::fwrite(old,12,6144,file)!=6144 || std::fclose(file))
        return 6;
}
