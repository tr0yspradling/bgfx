// ENV-01. Boundary, tie-break, cross-face tap and range checks.
#include "../../../tools/pbr-bake/cube.h"
#include <limits>
#include <cstdio>
#include <cmath>

using namespace pbr_bake;
static int checks;
#define REQUIRE(x) do { ++checks; if (!(x)) { std::fprintf(stderr,"line %d: %s\n",__LINE__,#x); return 1; } } while (0)

int main()
{
    Panorama image{4,2,{{1,2,3},{2,3,4},{3,4,5},{14,5,6},
                       {7,8,9},{8,9,10},{9,10,11},{20,11,12}}};
    const auto north=lookup(image,{0,1,0});
    const auto south=lookup(image,{0,-1,0});
    const auto wrap=lookup(image,{0,0,-1});
    REQUIRE(north.x==2.5 && north.y==3.5 && north.z==4.5);
    REQUIRE(south.x==8.5 && south.y==9.5 && south.z==10.5);
    REQUIRE(wrap.x==10.5 && wrap.y==6.5 && wrap.z==7.5);
    REQUIRE(lookup(image,{0,0,1}).x==5.5);
    REQUIRE(project({-1,1,-1}).face==1);
    REQUIRE(project({1,1,-1}).face==0);
    REQUIRE(project({.5,1,1}).face==2);
    REQUIRE(project({.5,-1,1}).face==3);
    REQUIRE(project({0,0,1}).face==4);
    REQUIRE(project({0,0,-1}).face==5);
    for (unsigned f=0;f<6;++f)
        for (double u:{-.875,.125,.625})
            for (double v:{-.375,.125,.875})
            {
                const auto out=project(faceRay(f,u,v));
                REQUIRE(f==out.face && std::abs(u-out.u)<1.e-13 && std::abs(v-out.v)<1.e-13);
            }
    Cube cube;
    std::string reason;
    REQUIRE(buildCube(image,8,cube,reason));
    REQUIRE(cube.levels.size()==4 && cube.levels[0].pixels.size()==384);
    const auto before=cube.levels[0].pixels[13].r;
    for (unsigned n:{0,3,31,2049})
        REQUIRE(!buildCube(image,n,cube,reason) && !reason.empty());
    for (float x:{-1.0f,std::numeric_limits<float>::infinity(),std::numeric_limits<float>::quiet_NaN()})
    {
        Panorama bad=image;
        bad.pixels.back().b=x;
        REQUIRE(!buildCube(bad,8,cube,reason));
    }
    Panorama bad=image;
    bad.pixels.pop_back();
    REQUIRE(!buildCube(bad,8,cube,reason));
    bad=image;
    bad.width=0xffffffff;
    REQUIRE(!buildCube(bad,8,cube,reason));
    REQUIRE(cube.levels.size()==4 && cube.levels[0].pixels[13].r==before);

    // One texel per face. At a junction average all three incident values.
    CubeLevel& last=cube.levels.back();
    for (unsigned i=0;i<6;++i)
        last.pixels[i]={float(i),0,0};
    REQUIRE(std::abs(sample(last,{1,1,1}).x-2)<1.e-12);
    REQUIRE(std::abs(sample(last,{-1,-1,-1}).x-3)<1.e-12);
    REQUIRE(std::abs(sample(last,{0,1,-1}).x-3.5)<1.e-12);
    const Vec3 v{0,0,1};
    const double a=sample(cube,v,0).x,b=sample(cube,v,1).x;
    REQUIRE(sample(cube,v,-1).x==a && sample(cube,v,9).x==4);
    REQUIRE(std::abs(sample(cube,v,.25).x-(a*.75+b*.25))<1.e-13);
    std::printf("passed %d checks\n",checks);
}
