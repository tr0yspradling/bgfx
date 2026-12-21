// Independent M3 reference. All integrals use original analytic radiance.
#pragma once

#include "sky.h"
#include "quadrature.h"

namespace reference
{
    struct SkySingle { Rgb a{}, b{}; };

    namespace single_detail
    {
        inline Vec cross(Vec a, Vec b)
        {
            return {a.y*b.z-a.z*b.y,a.z*b.x-a.x*b.z,a.x*b.y-a.y*b.x};
        }

        inline Vec unit(Vec a)
        {
            const double s = 1/std::sqrt(dot(a,a));
            return {a.x*s,a.y*s,a.z*s};
        }

        struct Frame
        {
            Vec x, y;

            Frame(Vec z, Vec preferred)
            {
                y = cross(z,preferred);
                if (dot(y,y)<1e-18)
                    y = cross(z,std::abs(z.x)<.8 ? Vec{1,0,0} : Vec{0,1,0});
                y = unit(y);
                x = cross(y,z);
            }

            Vec radial(double phi) const
            {
                const double c = std::cos(phi), s = std::sin(phi);
                return {c*x.x+s*y.x,c*x.y+s*y.y,c*x.z+s*y.z};
            }
        };

        inline void accumulate(SkySingle& sum, Rgb light, double t, double weight)
        {
            const double b = fresnel(0,std::min(t,1.));
            for (int i=0; i<3; ++i)
            {
                sum.a[i] += light[i]*(weight*(1-b));
                sum.b[i] += light[i]*(weight*b);
            }
        }
    }

    // Inputs are unit vectors with positive view cosine. Each active
    // integration uses 512*512*2^level nodes with independently jittered
    // Gauss panel boundaries. Orient azimuth along the projected view.
    inline SkySingle integrateSingle(const Sky& sky, Vec n, Vec v, double roughness,
        unsigned level, unsigned seed)
    {
        const double mu = dot(n,v), a = alpha(roughness);
        const unsigned angles = 512u << (level/2), radii = 512u << ((level+1)/2);
        const auto radial = rule(radii,seed^0x825763abu);
        const single_detail::Frame frame(n,v);
        SkySingle result{};

        // Partition the compact emitter smoothly between two coordinates.
        // At the mirror direction the GGX density in L is D/(4*mu).
        // Compare it with the peak emitter density k/(2*pi), keeping
        // the latter fixed so even off-axis tails receive explicit samples.
        const double k = sky.sharpness, split = 2*mu*k/pi;
        for (auto [x,wx] : rule(angles,seed))
        {
            const Vec tangent = frame.radial(2*pi*x);
            const double c = dot(v,tangent);
            const double d = std::hypot(mu,c);
            const double end = c>0 ? std::atan2(c+d,a*mu) : std::atan2(mu,a*(d-c));
            for (auto [u,wu] : radial)
            {
                // Full-azimuth extension of slopes() in quadrature.h.
                const double beta = end*u*u*u*(10+u*(-15+6*u));
                const double db = 30*end*u*u*(1-u)*(1-u)*wu;
                const double sn = std::sin(beta), cs = std::cos(beta);
                const double p = a*sn, length = std::sqrt(cs*cs+p*p);
                const double projected = mu*cs+c*p, t = projected/length;
                const double scale = 2*t/length;
                const Vec light{scale*(n.x*cs+tangent.x*p)-v.x,
                                scale*(n.y*cs+tangent.y*p)-v.y,
                                scale*(n.z*cs+tangent.z*p)-v.z};
                const double l = dot(n,light);
                if (l<=0)
                    continue;
                const double weight = 8*sn*projected*wx*db*l*visibility(a,mu,l);
                Rgb color = sky.broad(light);
                if (k>0)
                {
                    const double density = distribution(a,cs/length);
                    const Rgb sun = sky.sun(light);
                    for (int i=0; i<3; ++i)
                        color[i] += sun[i]*(density/(density+split));
                }
                single_detail::accumulate(result,color,t,weight);
            }
        }
        if (k<=0)
            return result;

        // In light space z = axis.L = 1 - range*u^2. Limit the cap at
        // exp(-80) of peak radiance. The complement D*split/(D+split)
        // is bounded by split even directly on a narrow reflection.
        const double range = std::min(2.,80/k);
        const Vec mirror{2*mu*n.x-v.x,2*mu*n.y-v.y,2*mu*n.z-v.z};
        const single_detail::Frame cap(sky.axis,mirror);
        const auto radius = rule(radii,seed^0x5b754941u);
        for (auto [x,wx] : rule(angles,seed^0x71b6f903u))
        {
            const Vec r = cap.radial(2*pi*x);
            for (auto [u,wu] : radius)
            {
                const double d = range*u*u, z = 1-d, s = std::sqrt(d*(2-d));
                const Vec light{z*sky.axis.x+s*r.x,z*sky.axis.y+s*r.y,z*sky.axis.z+s*r.z};
                const double l = dot(n,light);
                if (l<=0)
                    continue;
                const Vec sum{light.x+v.x,light.y+v.y,light.z+v.z};
                const double length = std::sqrt(dot(sum,sum));
                const double density = distribution(a,std::min((mu+l)/length,1.));
                const double angle = 4*pi*range*u*wx*wu;
                const double weight = angle*l*visibility(a,mu,l)*density*split/(density+split);
                single_detail::accumulate(result,sky.sun(light),length/2,weight);
            }
        }
        return result;
    }
}
