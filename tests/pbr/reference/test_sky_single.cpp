// Independent controls for the full single-scatter sky integral.
#include "sky_single.h"
#include <cstdio>

using namespace reference;

namespace
{
    bool ok = true;
    void check(const char* label, double actual, double expected, double tolerance)
    {
        const bool pass = std::abs(actual-expected) <= tolerance;
        std::printf("%s  %.12g expected %.12g delta %.6g %s\n",
            label,actual,expected,actual-expected,pass ? "pass" : "FAIL");
        ok &= pass;
    }

    // At N=V=sun axis the integrand is independent of azimuth. Simpson panels
    // in log(1 + (1-l)/alpha^2) resolve both peaks directly in light space.
    Basis axial(double r, double k)
    {
        constexpr int count = 1000000;
        const double a2 = std::pow(r,4);
        const double dx = std::log1p(1/a2)/count;
        Basis sum{};
        for (int i=0; i<=count; ++i)
        {
            const double d = a2*std::expm1(dx*i);
            const double l = 1-d, h = std::sqrt(1-d/2);
            const Basis b = kernel(r,1,l,h,h);
            const double coeff = i==0 || i==count ? 1 : (i%2 ? 4 : 2);
            const double w = (coeff/3)*2*pi*l*std::exp(-k*d)*(a2+d)*dx;
            sum.a += w*b.a;
            sum.b += w*b.b;
        }
        return sum;
    }
}

int main(int argc, char** argv)
{
    constexpr Vec n{0,0,1};
    Sky sky{};
    sky.base = {1,2,4};
    const auto white = integrateSingle(sky,n,n,1,0,42);
    for (int i=0; i<3; ++i)
        check("uniform",white.a[i]+white.b[i],sky.base[i]*(1-std::log(2.)),1e-10);

    sky.base = {};
    sky.axis = n;
    sky.sharpness = 11200;
    sky.peak = {1,0,5};
    for (double r : {.06,.18,.5,1.})
    {
        const Basis target = axial(r,sky.sharpness);
        const auto value = integrateSingle(sky,n,n,r,0,123);
        check("axial A",value.a[2],5*target.a,1e-8*target.a);
        check("axial B",value.b[0],target.b,1e-7*target.b);
        check("zero",value.a[1]+value.b[1],0,0);
    }

    const Vec v{std::sqrt(1-.01*.01),0,.01};
    sky.axis = {-v.x,0,v.z};
    const auto fine = integrateSingle(sky,n,v,.06,2,1009);
    for (unsigned level : {0u,1u,2u})
    {
        const auto value = integrateSingle(sky,n,v,.06,level,373);
        check("grazing A",value.a[0],fine.a[0],.0003*fine.a[0]);
        check("grazing B",value.b[0],fine.b[0],.0003*fine.b[0]);
    }
    // Optional original .field files. Align the mirror with the emitter
    // (or +Z for fields without one) and test two independent partitions.
    for (int arg=1; arg<argc; ++arg)
    {
        Sky field{};
        if (!field.load(argv[arg]))
            return 2;
        const Vec a = field.axis;
        const Vec t = std::abs(a.x)<.8 ? Vec{0,a.z,-a.y} : Vec{-a.z,0,a.x};
        const double mu = .03, s = std::sqrt((1-mu*mu)/dot(t,t));
        const Vec normal{mu*a.x+s*t.x,mu*a.y+s*t.y,mu*a.z+s*t.z};
        const Vec eye{2*mu*normal.x-a.x,2*mu*normal.y-a.y,2*mu*normal.z-a.z};
        for (double r : {.06,.48,.85})
        {
            const auto target = integrateSingle(field,normal,eye,r,2,1009);
            for (unsigned level : {0u,1u,2u})
            {
                std::printf("%s mu %.2f r %.2f level %u seed 373 vs 1009 at level 2\n",
                    argv[arg],mu,r,level);
                const auto value = integrateSingle(field,normal,eye,r,level,373);
                for (int i=0; i<3; ++i)
                {
                    check("field A",value.a[i],target.a[i],.005*std::max(.01,target.a[i]));
                    check("field B",value.b[i],target.b[i],.005*std::max(.01,target.b[i]));
                }
            }
        }
    }
    return ok && fine.a[0]>0 && fine.b[0]>0 ? 0 : 1;
}
