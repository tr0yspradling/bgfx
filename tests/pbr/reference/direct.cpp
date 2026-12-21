// Independent double-precision direct-light reference, one world-space
// sample per line. Input: r m C.rgb N.xyz V.xyz L.xyz I.rgb.
// Output: single.rgb multiple.rgb diffuse.rgb, including projected irradiance.
#include "quadrature.h"

#include <array>
#include <charconv>
#include <iomanip>
#include <iostream>
#include <map>
#include <sstream>
#include <string>
#include <string_view>

namespace
{
    using namespace reference;
    using RGB = std::array<double,3>;

    struct Sample
    {
        double r, m;
        RGB color;
        Vec n, v, l;
        RGB illuminance;
    };

    bool normalize(Vec& x)
    {
        const double length = std::hypot(x.x,x.y,x.z);
        if (!(length > 0 && std::isfinite(length)))
            return false;
        x = {x.x/length,x.y/length,x.z/length};
        return true;
    }

    bool read(const std::string& line, Sample& s)
    {
        std::istringstream in(line);
        if (!(in >> s.r >> s.m >> s.color[0] >> s.color[1] >> s.color[2]
                 >> s.n.x >> s.n.y >> s.n.z >> s.v.x >> s.v.y >> s.v.z
                 >> s.l.x >> s.l.y >> s.l.z
                 >> s.illuminance[0] >> s.illuminance[1] >> s.illuminance[2]))
            return false;
        in >> std::ws;
        for (double x : {s.r,s.m,s.color[0],s.color[1],s.color[2]})
            if (!(x >= 0 && x <= 1))
                return false;
        for (double i : s.illuminance)
            if (!(i >= 0 && std::isfinite(i)))
                return false;
        return in.eof() && normalize(s.n) && normalize(s.v) && normalize(s.l);
    }

    // Reuse only exact arguments within the current process. The average
    // uses an independent cosine rule, and no row interpolation is involved.
    struct Integrator
    {
        Nodes views, azimuth, radius;
        std::map<double,Basis> averages;
        std::map<std::pair<double,double>,Basis> directional;

        explicit Integrator(unsigned order)
            : views(rule(std::max(64u,order/4),1701)),
              azimuth(rule(order,1702)), radius(rule(order,1703))
        {
            // v = x^2 resolves the narrow near-horizon contribution to
            // the small missing-energy denominator at low roughness.
            for (auto& [v,w] : views)
            {
                w *= 2*v;
                v *= v;
            }
        }

        Basis row(double r, double cosine)
        {
            auto [it, fresh] = directional.try_emplace({r,cosine});
            if (fresh)
                it->second = slopes(r,cosine,azimuth,radius).basis;
            return it->second;
        }

        std::array<double,9> direct(const Sample& s, bool compensated)
        {
            std::array<double,9> out{};
            const auto g = geometry(s.n,s.n,s.v,s.l);
            if (!g.lit())
                return out;

            const double r = std::max(0.06,s.r);
            auto [it, fresh] = averages.try_emplace(r);
            if (fresh)
                it->second = average(r,views,azimuth,radius);
            const Basis view = row(r,g.v), light = row(r,g.l);
            const Basis weights = kernel(r,g.v,g.l,g.h,g.t);
            for (unsigned i = 0; i < 3; ++i)
            {
                const auto f = evaluate(s.color[i],s.m,weights,view,light,it->second,compensated);
                const double incident = g.l*s.illuminance[i];
                out[i] = incident*f.ss;
                out[i+3] = incident*f.ms;
                out[i+6] = incident*f.diffuse;
            }
            return out;
        }
    };
}

int main(int argc, char** argv)
{
    unsigned order = 128;
    bool compensated = false;
    for (int i = 1; i < argc; ++i)
    {
        const std::string_view arg = argv[i];
        if (arg == "--compensated")
            compensated = true;
        else if (arg == "--order" && i+1 < argc)
        {
            const std::string_view value = argv[++i];
            const auto end = value.data()+value.size();
            const auto parse = std::from_chars(value.data(),end,order);
            if (parse.ec != std::errc{} || parse.ptr != end || order < 128 || order > 1024 || order%128)
                return 2;
        }
        else
            return 2;
    }

    Integrator referenceModel(order);
    std::cout << std::setprecision(17);
    std::string line;
    unsigned number = 0;
    while (std::getline(std::cin,line))
    {
        ++number;
        Sample s;
        if (!read(line,s))
        {
            std::cerr << "Invalid direct sample on line " << number << '\n';
            return 1;
        }
        const auto out = referenceModel.direct(s,compensated);
        for (double x : out)
            if (!(x >= 0 && std::isfinite(x)))
            {
                std::cerr << "Invalid radiance on line " << number << '\n';
                return 1;
            }
        for (unsigned i = 0; i < out.size(); ++i)
            std::cout << (i ? " " : "") << out[i];
        std::cout << '\n';
    }
    return std::cin.bad() || !std::cout;
}
