// Independent wide-lobe normalization, compact emitter and refinement checks.
#include "sky_wide.h"
#include <cstdio>

int main()
{
    using namespace reference;
    unsigned failures = 0;
    auto check = [&](const char* name, double x, double y, double tolerance, bool reject=false) {
        const bool good = std::isfinite(x) && ((std::abs(x-y) <= tolerance) != reject);
        failures += !good;
        std::printf("%s %.16g %.16g %.3g %s %s\n",name,x,y,tolerance,
            reject ? "reject" : "accept",good ? "pass" : "fail");
    };
    Sky uniform{}, beam{};
    uniform.base = {0.2,1,3};
    beam.sharpness = 24000;
    beam.peak = {24000,12000,3000};
    for (double roughness : {.06,.08,.48,.85,1.})
    {
        SkyWide previous{};
        Basis mean{};
        for (unsigned level=0; level<3; ++level)
        {
            const unsigned seed = 5013+19*level;
            std::printf("roughness %.2f level %u seed %u\n",roughness,level,seed);
            const WideRule q(roughness,level,seed);
            for (double mu : {0.,1e-10,1e-9,1e-8,1e-7,1e-6,.001,.2,.8,1.})
                check("bounded energy",q.view(mu).energy(),.5,.500000000001);
            const SkyWide white = q.integrate(uniform,{0,1,0});
            for (unsigned i=0; i<3; ++i)
            {
                check("constant",white.irradiance[i],uniform.base[i],1e-10);
                check("diffuse",white.diffuse[i],uniform.base[i],1e-10);
                check("multiple",white.multiple[i],uniform.base[i],1e-9);
            }
            const auto spot = q.integrate(beam,{0,0,1});
            // 2*k integral mu exp(-k(1-mu)) dmu on [0,1].
            check("aligned",spot.irradiance[0],2*(1-1/beam.sharpness),1e-10);
            check("missed source",0,spot.irradiance[0],.01,true);
            const auto edge = q.integrate(beam,{1,0,0});
            // Integral of max(cos(phi),0) is 2. Integrate the remaining
            // polar angle by uniform midpoint steps across the half sphere.
            double horizon = 0;
            constexpr unsigned steps = 131072;
            for (unsigned i=0; i<steps; ++i)
            {
                const double t = pi*(i+.5)/steps;
                horizon += 2*beam.sharpness*std::sin(t)*std::sin(t)
                    *std::exp(beam.sharpness*(std::cos(t)-1))/steps;
            }
            check("horizon",edge.irradiance[0],horizon,1e-9);
            check("point approximation",0,horizon,1e-5,true);
            check("unweighted multiple",edge.multiple[0],horizon,.0001,true);
            check("unweighted diffuse",edge.diffuse[0],horizon,1e-6,true);
            if (roughness == 1)
                check("rough mean",q.mean.energy(),4*(1-std::log(2.))/3,1e-7);
            if (level)
            {
                check("mean convergence",q.mean.energy(),mean.energy(),1e-7);
                check("diffuse convergence",edge.diffuse[0],previous.diffuse[0],1e-7);
                check("multiple convergence",edge.multiple[0],previous.multiple[0],.001*edge.multiple[0]);
            }
            previous = edge;
            mean = q.mean;
        }
    }
    return failures != 0;
}
