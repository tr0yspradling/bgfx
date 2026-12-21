#include "specular.h"
#include "convolution.h"

namespace pbr_bake
{
    namespace
    {
        struct Ray
        {
            Vec3 direction;
            double footprint;
        };

        bool lobe(const Cube& input,unsigned level,unsigned samples,unsigned workers,
                  CubeLevel& result,std::string& reason)
        {
            const double r=filterRoughness(level);
            const double alpha=r*r,a2=alpha*alpha;
            std::vector<Ray> rays;
            rays.reserve(samples);
            double mass=0;
            for (unsigned i=0;i<samples;++i)
            {
                // Under D(H) cos(theta_h) the squared GGX slope has
                // CDF s/(s+alpha²). For V=N the reflected elevation
                // angle doubles, giving nl=(1-s)/(1+s).
                const double u=(i+.5)/samples;
                const double s=a2*u/(1-u);
                if (s>=1)
                    continue;
                const double z=(1-s)/(1+s),radial=2*std::sqrt(s)/(1+s),phi=azimuth(i,samples);
                // p(L)=D(H)/4. The denominator is the full candidate
                // count, including rays discarded below the horizon.
                const double width=(s+a2)/(1+s);
                const double footprint=4*std::numbers::pi*width*width/(a2*samples);
                rays.push_back({{radial*std::cos(phi),radial*std::sin(phi),z},footprint});
                mass+=z;
            }
            if (!(mass>0))
            {
                reason="no specular samples hit the hemisphere";
                return false;
            }
            const unsigned edge=input.levels.front().size;
            return filterLevel(256>>level,workers,[&](const Frame& frame)
            {
                Vec3 sum{};
                for (const auto& ray:rays)
                {
                    const Vec3 d=frame.world(ray.direction);
                    const double lod=sourceLevel(d,ray.footprint,edge);
                    sum+=sample(input,d,lod)*ray.direction.z;
                }
                return sum*(1/mass);
            },result,reason);
        }
    }

    bool bakeSpecular(const Cube& source,unsigned samples,unsigned workers,Cube& out,std::string& reason,
                      Sampling mode)
    {
        if (mode>Sampling::EqualWork || !workers || workers>64 || !std::has_single_bit(samples)
        ||  samples<1024 || samples>131072 || !validChain(source))
        {
            reason="specular requires a complete cube, 1024 to 131072 dyadic samples and 1 to 64 workers";
            return false;
        }
        Cube next;
        next.levels.resize(7);
        for (unsigned j=0;j<7;++j)
            if (!lobe(source,j,filterSamples(samples,j,mode),workers,next.levels[j],reason))
                return false;
        out=std::move(next);
        return true;
    }
}
