// Diagnostic baseline. The narrow-source test rejects this cosine estimator
// before promotion into a production bake.
#include "../../../tools/pbr-bake/convolution.h"

namespace pbr_bake
{
    bool bakeCosine(const Cube& source,unsigned samples,unsigned workers,
                     CubeLevel& result,std::string& reason)
    {
        if (!std::has_single_bit(samples) || samples<4096 || samples>262144
        ||  !validChain(source))
        {
            reason="diffuse requires a full source chain and 4096 to 262144 dyadic samples";
            return false;
        }
        struct Point { Vec3 direction; double footprint; };
        std::vector<Point> points(samples);
        for (unsigned i=0;i<samples;++i)
        {
            const double t=(i+.5)/samples;
            const double phi=azimuth(i,samples),r=std::sqrt(t),z=std::sqrt(1-t);
            points[i]={{r*std::cos(phi),r*std::sin(phi),z},std::numbers::pi/(samples*z)};
        }

        const unsigned n=source.levels.front().size;
        return filterLevel(32,workers,[&](const Frame& frame)
        {
            Vec3 sum{};
            for (const auto& p:points)
            {
                const Vec3 ray=frame.world(p.direction);
                sum+=sample(source,ray,sourceLevel(ray,p.footprint,n));
            }
            return sum*(1./samples);
        },result,reason);
    }
}
