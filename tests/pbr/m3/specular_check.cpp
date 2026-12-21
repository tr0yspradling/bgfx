// ENV-02. Save raw floating point levels before container quantization.
#include "../../../tools/pbr-bake/specular.h"
#include <cstdlib>
#include <cstring>
#include <cstdio>

using namespace pbr_bake;
int main(int argc,char** argv)
{
    if (argc!=7 && argc!=8)
        return 2;
    const auto edge=unsigned(std::atoi(argv[2])),count=unsigned(std::atoi(argv[3]));
    const auto jobs=unsigned(std::atoi(argv[4]));
    const auto mode=argc==7 ? Sampling::EqualWork : Sampling::Uniform;
    if (argc==8 && 0!=std::strcmp(argv[7],"uniform"))
        return 2;
    Panorama pano;
    std::string error;
    Cube source,out;
    if (!loadPanorama(argv[1],"linear-srgb",std::atof(argv[5]),pano,error)
    || !buildCube(pano,edge,source,error) || !bakeSpecular(source,count,jobs,out,error,mode))
    {
        std::fprintf(stderr,"%s\n",error.c_str());
        return 3;
    }
    if (out.levels.size()!=7)
        return 4;
    const auto* old=out.levels.front().pixels.data();
    if (bakeSpecular(Cube{},count,jobs,out,error) || error.empty()
    ||  bakeSpecular(source,count,0,out,error) || error.empty()
    ||  bakeSpecular(source,0,jobs,out,error) || error.empty()
    ||  bakeSpecular(source,2049,jobs,out,error) || error.empty()
    ||  old!=out.levels.front().pixels.data())
        return 5;
    auto* file=std::fopen(argv[6],"wbx");
    if (!file)
        return 6;
    for (unsigned level=0;level<7;++level)
    {
        const auto& l=out.levels[level];
        const size_t n=256>>level;
        if (l.size!=n || l.pixels.size()!=6*n*n || std::fwrite(l.pixels.data(),12,6*n*n,file)!=6*n*n)
            return 7;
        const unsigned sent=filterSamples(count,level,mode);
        if ((mode==Sampling::Uniform && sent!=count)
         || (mode==Sampling::EqualWork && sent!=std::min(131072u,count<<(2*level))))
            return 8;
        std::printf("%u %.17g %u\n",l.size,filterRoughness(level),sent);
    }
    return std::fclose(file)?8:0;
}
