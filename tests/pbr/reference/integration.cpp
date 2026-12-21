// BRDF-02. Double the actual quadrature budget at each level. Independently
// integrate the view average and the two broad lobes on different partitions.
#include "quadrature.h"
#include <cstdio>
#include <cstdlib>

namespace
{
    using namespace reference;

    struct Sample { Basis coefficients; double weight; };

    bool sweep(double r, unsigned seed, unsigned level)
    {
        const auto az = rule(512u<<((level+1)/2),seed);
        const auto rad = rule(512u<<(level/2),seed+1);
        const unsigned nv=64u<<((level+2)/3), np=64u<<((level+1)/3), nr=64u<<(level/3);
        const auto mean = average(r,rule(nv,seed+2),rule(np,seed+3),rule(nr,seed+4));
        std::printf("average %.17g %.17g\n",mean.a,mean.b);
        const auto phi = rule(np,seed+5), radius = rule(nr,seed+6);
        std::vector<Sample> incoming;
        for (auto [l,w] : rule(nv,seed+7))
            incoming.push_back({slopes(r,l,phi,radius).basis,2*pi*l*w});
        double v;
        while (std::scanf("%lf",&v) == 1)
        {
            if (!(v >= 0 && v <= 1))
                return false;
            const auto ray = slopes(r,v,az,rad);
            const auto view = ray.basis;
            std::printf("direction %.17g %.17g %.17g %.17g %.17g\n",
                v,view.a,view.b,ray.lambert,ray.solidAngle);
            // At the exact horizon only the one-sided lookup is defined.
            if (v == 0)
                continue;
            for (double color : {0.,0.04,0.18,0.22,0.55,0.93,1.})
            for (double metal : {0.,0.37,1.})
            for (const bool full : {false,true})
            {
                // The kernel has already been integrated over l and phi.
                const double ss = (1-metal)*view.single(0.04)+metal*view.single(color);
                double ms = 0, diffuse = 0;
                for (auto [light,weight] : incoming)
                {
                    const auto terms = evaluate(color,metal,{},view,light,mean,full);
                    ms += weight*terms.ms;
                    diffuse += weight*terms.diffuse;
                }
                const double reflected = reflectance(0.04,view,mean,full);
                const double symbolic = (1-metal)*(reflected+color*(1-reflected))
                                      + metal*reflectance(color,view,mean,full);
                std::printf("lobes %.17g %.17g %.17g %d %.17g %.17g %.17g %.17g\n",
                    v,color,metal,int(full),ss,ms,diffuse,symbolic);
            }
        }
        return std::feof(stdin) && !std::ferror(stdin);
    }
}

int main(int argc, char** argv)
{
    if (argc != 4)
        return 2;
    const double r = std::atof(argv[1]);
    const auto seed = std::strtoul(argv[2],nullptr,10);
    const int level = std::atoi(argv[3]);
    if (!(r >= 0 && r <= 1) || seed == 0 || level < 0 || level > 6)
        return 2;
    return sweep(r,unsigned(seed),unsigned(level)) ? 0 : 1;
}
