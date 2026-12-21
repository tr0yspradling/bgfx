#include "separate.h"
#include <limits>
#include <utility>

namespace pbr_bake
{
    namespace
    {
        bool subtract(double value,double contribution,double& remainder)
        {
            remainder=value-contribution;
            if (remainder>=0)
                return true;
            // Relative FP32 tolerance down to the half-ULP rounding interval
            // of zero. No fixed scene-dependent black threshold.
            constexpr double eps=std::numeric_limits<float>::epsilon();
            constexpr double halfStep=.5*std::numeric_limits<float>::denorm_min();
            if (-remainder>std::max(2*eps*value,halfStep))
                return false;
            remainder=0;
            return true;
        }
    }

    bool separate(const Panorama& full,const CompactLight& light,Panorama& residual,std::string& reason)
    {
        auto fail=[&](const char* message) { reason=message; return false; };
        const unsigned w=full.width,h=full.height;
        if (!h || h>2048 || w!=2*h || full.pixels.size()!=size_t(w)*h)
            return fail("expected a complete 2:1 panorama through 4096 by 2048");
        const double lengthSquared=dot(light.axis,light.axis);
        if (!std::isnormal(lengthSquared))
            return fail("expected a finite nonzero, normalizable compact light axis");
        const Vec3 axis=unit(light.axis);
        const Vec3 peak=light.peak;
        const double maximum=std::max({peak.x,peak.y,peak.z});
        if (!physical(peak) || maximum==0 || maximum>65504)
            return fail("expected finite nonnegative compact light RGB with peak in (0,65504]");
        if (!(light.sharpness>=4096 && light.sharpness<=65536))
            return fail("expected compact light sharpness in [4096,65536]");

        Panorama next{w,h,{}};
        next.pixels.reserve(full.pixels.size());
        constexpr double pi=std::numbers::pi;
        for (unsigned y=0;y<h;++y)
        {
            const double theta=pi*((y+.5)/h);
            const double radial=std::sin(theta),up=std::cos(theta);
            for (unsigned x=0;x<w;++x)
            {
                const Vec3 source=rgb(full.pixels[size_t(y)*w+x]);
                if (!physical(source))
                    return fail("expected finite nonnegative source radiance");
                const double phi=2*pi*((x+.5)/w-.5);
                const Vec3 ray{radial*std::sin(phi),up,radial*std::cos(phi)};
                const double cosine=std::min(1.,dot(axis,ray));
                const Vec3 value=peak*std::exp(light.sharpness*(cosine-1));
                Vec3 rest;
                if (!subtract(source.x,value.x,rest.x) || !subtract(source.y,value.y,rest.y)
                    || !subtract(source.z,value.z,rest.z))
                    return fail("declared compact light exceeds source radiance");
                // Each difference is bounded above by its finite FP32 input.
                next.pixels.push_back(packed(rest));
            }
        }
        residual=std::move(next);
        reason.clear();
        return true;
    }
}
