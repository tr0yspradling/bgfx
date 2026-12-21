#include "../../../examples/58-pbr-materials/study.h"
#include <cstdio>
#include <limits>

#define CHECK(expr) do { if (!(expr)) { std::fprintf(stderr,"failed line %u\n",__LINE__); return 1; } } while(0)

int main()
{
    study::State s;
    using Mode=bgfx::pbr::LightingMode;
    const auto initial=s.light();
    CHECK(s.orbit && s.labels && !s.spheres && !s.outdoor && s.mode()==Mode::Combined);
    CHECK(initial.orthographic && initial.eye[2]==1 && initial.scattering==bgfx::pbr::Scattering::Compensated);
    CHECK(s.angle==0 && s.intensity()==1 && initial.environment.rotation[3]==1);
    s.key(' ');
    s.tick(1);
    CHECK(!s.orbit && s.angle==0);
    s.key('[');
    CHECK(s.angle==359);
    s.key(']');
    s.key(' ');
    for (int i=0;i<4;++i)
    {
        s.tick(6);
        const auto lamp=s.light();
        const double angle=(i+1)*std::numbers::pi*.25;
        for (int j=0;j<3;++j)
            CHECK(lamp.toLight[j]==initial.toLight[j] && lamp.illuminance[j]==initial.illuminance[j]);
        CHECK(std::abs(lamp.environment.rotation[1]-std::sin(angle))<1.e-6);
        CHECK(std::abs(lamp.environment.rotation[3]-(i==3 ? 1 : std::cos(angle)))<1.e-6);
    }
    CHECK(s.angle==0);
    for (double dt : {-1.,std::numeric_limits<double>::infinity(),std::numeric_limits<double>::quiet_NaN()})
        s.tick(dt);
    CHECK(s.angle==0);
    for (int i=0;i<1440;++i)
    {
        CHECK(s.angle==i*.25);
        s.tick(1./60.);
    }
    CHECK(s.angle==0);
    s.key('s');
    s.key('g');
    s.key('h');
    CHECK(s.outdoor && s.spheres && !s.labels);
    s.key(9);
    s.turn(-15);
    CHECK(!s.outdoor && !s.orbit && s.angle==345);
    s.turn(375);
    CHECK(s.angle==0);
    constexpr int modes[]={17,0,1,19,20,11,4,5,6,18};
    for (unsigned i=0;i<10;++i)
    {
        s.key('0'+i);
        CHECK(int(s.mode())==modes[i]);
    }
    s.key('f');
    CHECK(s.mode()==Mode::Diagnostics);
    for (int i=0;i<25;++i) s.key('-');
    CHECK(s.intensity()==0);
    s.key('=');
    s.key('+');
    CHECK(s.intensity()==.5);
    for (int i=0;i<25;++i) s.key('+');
    CHECK(s.intensity()==4);
    s.key('r');
    CHECK(s.intensity()==1 && s.angle==0 && s.orbit && s.labels && !s.spheres && s.mode()==Mode::Combined);
    std::puts("wrapped yaw, two skies, bounded intensity, ten modes, geometry, overlay and fixed light passed");
}
