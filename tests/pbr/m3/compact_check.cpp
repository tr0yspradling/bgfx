// ENV-02. Response to a unit peak, plus an optional matching residual.
#include "../../../tools/pbr-bake/compact.h"
#include "../../../tools/pbr-bake/separate.h"
#include "../../../tools/pbr-bake/specular.h"
#include <cstdio>
#include <cstdlib>
#include <limits>

using namespace pbr_bake;

int main(int argc,char** argv)
{
    if (argc!=3 && argc!=13)
        return 2;
    const double k=std::atof(argv[1]);
    std::vector<float> response;
    std::string reason;
    if (!bakeCompact(k,response,reason) || response.size()!=512*128)
        return 3;
    const auto saved=response;
    for (double bad:{0.,4095.99,65536.01,std::numeric_limits<double>::quiet_NaN()})
        if (bakeCompact(bad,response,reason) || reason.empty() || response!=saved)
            return 4;
    auto* file=std::fopen(argv[2],"wbx");
    if (!file || std::fwrite(response.data(),sizeof(float),response.size(),file)!=response.size()
        || std::fclose(file))
        return 5;
    if (argc==3)
        return 0;

    const double scale=std::atof(argv[4]);
    const CompactLight lamp{{std::atof(argv[5]),std::atof(argv[6]),std::atof(argv[7])},
                            Vec3{std::atof(argv[8]),std::atof(argv[9]),std::atof(argv[10])}*scale,k};
    Panorama input,background;
    Cube source,filtered;
    if (!loadPanorama(argv[3],"linear-srgb",scale,input,reason)
    ||  !separate(input,lamp,background,reason)
    ||  !buildCube(background,512,source,reason)
    ||  !bakeSpecular(source,1024,unsigned(std::atoi(argv[11])),filtered,reason))
    {
        std::fprintf(stderr,"%s\n",reason.c_str());
        return 6;
    }
    std::printf("%.17g %.17g %.17g\n",lamp.peak.x,lamp.peak.y,lamp.peak.z);
    file=std::fopen(argv[12],"wbx");
    if (!file || filtered.levels.size()!=7)
        return 7;
    for (const auto& level:filtered.levels)
        if (std::fwrite(level.pixels.data(),12,level.pixels.size(),file)!=level.pixels.size())
            return 8;
    return std::fclose(file)?9:0;
}
