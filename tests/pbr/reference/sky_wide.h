// Independent full-hemisphere lighting for the reciprocal broad lobes.
// For validated unit directions and the compensated dielectric endpoint.
#pragma once

#include "quadrature.h"
#include "sky.h"

namespace reference
{
    struct SkyWide
    {
        Rgb irradiance{}, diffuse{}, multiple{};
    };

    struct WideRule
    {
        Basis mean{};

        // Use denser columns near grazing. The table contains independently
        // integrated A,B, with no half precision conversion or bake inputs.
        WideRule(double roughness, unsigned level, unsigned seed)
            : polar(rule(512u << (level/2),seed))
            , azimuth(rule(512u << ((level+1)/2),seed+1))
        {
            const unsigned columns = 128+64*level;
            const auto a = rule(128+32*level,seed+2);
            const auto b = rule(160+32*level,seed+3);
            for (unsigned i=0; i<=columns; ++i)
            {
                const double u = double(i)/columns;
                grid.push_back(slopes(roughness,u*u,a,b).basis);
            }
            for (auto [u,w] : polar)
            {
                const auto row = view(u*u);
                mean.a += 4*w*u*u*u*row.a;
                mean.b += 4*w*u*u*u*row.b;
            }
            for (auto [u,w] : azimuth)
                circle.push_back({std::cos(2*pi*u),std::sin(2*pi*u),2*w});
        }

        Basis view(double cosine) const
        {
            // Local cubic interpolation in sqrt(mu), one sided at endpoints.
            const double x = std::sqrt(cosine)*(grid.size()-1);
            // At the horizon E(0)=1. A one-sided cubic in sqrt(mu)
            // overshoots that limit at small roughness. Use the secant
            // in mu across the first interval, preserving convex weights.
            if (x < 1)
                return {std::lerp(grid[0].a,grid[1].a,x*x),
                        std::lerp(grid[0].b,grid[1].b,x*x)};
            const int j = std::clamp(int(x)-1,0,int(grid.size())-4);
            const double t = x-j;
            const auto interpolate = [&,this](double Basis::*member) {
                return (grid[j].*member)*((1-t)*(2-t)*(3-t)/6)
                     + (grid[j+1].*member)*(t*(2-t)*(3-t)/2)
                     + (grid[j+2].*member)*(t*(t-1)*(3-t)/2)
                     + (grid[j+3].*member)*(t*(t-1)*(t-2)/6);
            };
            return {interpolate(&Basis::a),interpolate(&Basis::b)};
        }

        SkyWide integrate(const Sky& sky, Vec n) const
        {
            SkyWide sum{};
            const auto add = [&](Rgb rgb, double mu, double weight) {
                const Basis row = view(mu);
                const double d = (1-reflectance(.04,row,mean,true))
                               / (1-reflectance(.04,mean,mean,true));
                const double m = (1-row.energy())/(1-mean.energy());
                for (unsigned i=0; i<3; ++i)
                {
                    const double value = weight*rgb[i];
                    sum.irradiance[i] += value;
                    sum.diffuse[i] += value*d;
                    sum.multiple[i] += value*m;
                }
            };

            const double r = std::hypot(n.x,n.y);
            const Vec tangent = r > 0 ? Vec{-n.y/r,n.x/r,0} : Vec{1,0,0};
            const Vec bitangent{-n.z*tangent.y,n.z*tangent.x,r};
            for (auto [u,w] : polar)
            {
                const double mu = u*u, s = std::sqrt(1-mu*mu);
                Rgb ring{};
                for (Vec p : circle)
                {
                    const Vec l{
                        mu*n.x+s*(p.x*tangent.x+p.y*bitangent.x),
                        mu*n.y+s*(p.x*tangent.y+p.y*bitangent.y),
                        mu*n.z+s*p.y*bitangent.z};
                    const auto rgb = sky.broad(l);
                    for (unsigned i=0; i<3; ++i)
                        ring[i] += p.z*rgb[i];
                }
                add(ring,mu,2*u*w*mu);
            }

            if (sky.sharpness > 0)
            {
                // Polar axis through the emitter. Map [0,1] to the entire
                // sphere with 1-cos(theta) = u^2 / (k(1-u^2)+u^2/2).
                // At large k this keeps the exponential's support resolved.
                const double c = std::clamp(dot(n,sky.axis),-1.,1.);
                const double s = std::sqrt(1-c*c);
                for (auto [u,w] : polar)
                {
                    const double den = sky.sharpness*(1-u*u)+.5*u*u;
                    const double z = u*u/den;
                    const double dz = 2*u*sky.sharpness*w/(den*den);
                    const double center = c*(1-z), radius = s*std::sqrt(z*(2-z));
                    if (center+radius <= 0)
                        continue;
                    // Mirror around the plane of n and the source, clipping
                    // each ring analytically to its visible arc.
                    const double arc = center >= radius ? pi : std::acos(-center/radius);
                    const double intensity = std::exp(-sky.sharpness*z);
                    for (auto [v,p] : azimuth)
                    {
                        const double mu = center+radius*std::cos(arc*v);
                        add(sky.peak,mu,2*arc/pi*p*dz*intensity*mu);
                    }
                }
            }
            return sum;
        }

    private:
        Nodes polar, azimuth;
        std::vector<Basis> grid;
        std::vector<Vec> circle;
    };
}
