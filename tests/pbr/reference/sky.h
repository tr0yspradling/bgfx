// Analytical radiance in original field coordinates. No panorama samples,
// cube reconstruction, GPU parameters, bakes or texture data enter this path.
#pragma once

#include "brdf.h"

#include <array>
#include <fstream>
#include <vector>

namespace reference
{
    using Rgb = std::array<double,3>;

    struct Sky
    {
        Vec axis{0,0,1};
        double sharpness = 0;
        Rgb peak{}, base{};

        Rgb sun(Vec d) const
        {
            if (sharpness == 0)
                return {};
            const Vec delta{d.x-axis.x,d.y-axis.y,d.z-axis.z};
            const double weight = std::exp(-0.5*sharpness*dot(delta,delta));
            return {peak[0]*weight,peak[1]*weight,peak[2]*weight};
        }

        Rgb broad(Vec d) const
        {
            Rgb value = base;
            for (unsigned c=0; c<3; ++c)
                value[c] += dot(slope[c],d);
            for (const auto& light : lobes)
            {
                const double weight = std::exp(light.k*(dot(light.pole,d)-1));
                for (unsigned c=0; c<3; ++c)
                    value[c] += light.color[c]*weight;
            }
            if (!panels.empty())
            {
                const double az = std::atan2(d.x,d.z);
                for (const auto& p : panels)
                {
                    const double dy = std::abs(d.y-p.y);
                    if (dy >= p.height+p.v)
                        continue;
                    const double delta = std::abs(az-p.phi);
                    const double dx = std::min(delta,2*pi-delta);
                    if (dx >= p.width+p.u)
                        continue;
                    const double w = std::min(1.,(p.width+p.u-dx)/(2*p.u))
                                   * std::min(1.,(p.height+p.v-dy)/(2*p.v));
                    for (unsigned c=0; c<3; ++c)
                        value[c] += w*p.color[c];
                }
            }
            return value;
        }

        bool load(const char* file)
        {
            std::ifstream in(file);
            Sky s;
            auto rgb = [&](Rgb& c)
            {
                for (double& x : c)
                    if (!(in >> x) || !(x >= 0 && std::isfinite(x)))
                        return false;
                return true;
            };
            if (!rgb(s.base))
                return false;
            for (unsigned c=0; c<3; ++c)
            {
                Vec& v = s.slope[c];
                if (!(in >> v.x >> v.y >> v.z) || !(std::sqrt(dot(v,v)) <= s.base[c]))
                    return false;
            }
            int count, windows;
            if (!(in >> count >> windows) || count < 0 || count > 1024 || windows < 0 || windows > 1024)
                return false;
            for (int j=0; j<count; ++j)
            {
                Lobe l;
                Vec& a = l.pole;
                if (!(in >> a.x >> a.y >> a.z >> l.k) || !(l.k > 0 && std::isfinite(l.k)) || !rgb(l.color))
                    return false;
                const double length = std::sqrt(dot(a,a));
                if (!(length > 0 && std::isfinite(length)))
                    return false;
                a = {a.x/length,a.y/length,a.z/length};
                if (l.k >= 4096)
                {
                    if (s.sharpness)
                        return false;
                    s.axis = a;
                    s.sharpness = l.k;
                    s.peak = l.color;
                }
                else
                    s.lobes.push_back(l);
            }
            for (int j=0; j<windows; ++j)
            {
                Panel p;
                if (!(in >> p.phi >> p.width >> p.y >> p.height >> p.u >> p.v) || !rgb(p.color)
                ||  !(std::abs(p.phi) <= pi && p.width >= p.u && p.u > 0 && p.width+p.u <= pi
                   && p.height >= p.v && p.v > 0 && p.height+p.v+std::abs(p.y) <= 1))
                    return false;
                s.panels.push_back(p);
            }
            in >> std::ws;
            if (!in.eof())
                return false;
            *this = std::move(s);
            return true;
        }

    private:
        struct Lobe { Vec pole; double k; Rgb color; };
        struct Panel { double phi, width, y, height, u, v; Rgb color; };
        Vec slope[3]{};
        std::vector<Lobe> lobes;
        std::vector<Panel> panels;
    };
}
