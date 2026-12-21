// Independent summation at a small resolution, deliberately without tiling.
#include "../../../tools/pbr-bake/diffuse.h"
#include <cstdio>

using namespace pbr_bake;
int main()
{
    std::string error;
    Panorama image{8,4,{}};
    for (unsigned i=0;i<32;++i)
        image.pixels.push_back({float(1+3*i),float(i==7?220:0),float(i%4)});
    for (unsigned size:{8,16,32})
    {
        Cube source;
        CubeLevel baked;
        if (!buildCube(image,size,source,error) || !bakeDiffuse(source,3,baked,error))
            return 1;
        const auto& atlas=source.levels.front();
        for (unsigned f=0;f<6;++f)
            for (unsigned i=0;i<32;++i)
            {
                const unsigned j=(19*i+f)%32;
                const Vec3 normal=center(f,i,j,32);
                Vec3 sum{};
                double mass=0;
                for (unsigned side=0;side<6;++side)
                    for (unsigned y=0;y<size;++y)
                        for (unsigned x=0;x<size;++x)
                        {
                            const double w=solidAngle(x,y,size)*std::max(0.,dot(normal,center(side,x,y,size)));
                            sum+=atlas.fetch(side,x,y)*w;
                            mass+=w;
                        }
                Vec3 delta=baked.fetch(f,i,j)-sum*(1/mass);
                if (dot(delta,delta)>4.e-11)
                    return 2;
            }
        if (bakeDiffuse(source,0,baked,error) || error.empty())
            return 3;
        source.levels.front().pixels.front().r=-1;
        if (bakeDiffuse(source,3,baked,error) || error.empty())
            return 4;
    }
    std::puts("passed 576 ungrouped sums");
}
