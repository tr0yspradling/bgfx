// Independent uniform-sky and directional-light integration.
// Each line contains id r m color.rgb N.xyz V.xyz L.xyz direct.rgb sky.rgb.
#include "quadrature.h"

#include <array>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <numeric>
#include <set>
#include <sstream>
#include <string>

namespace
{
    using namespace reference;
    using RGB = std::array<double,3>;
    struct Sample
    {
        unsigned id;
        double r, m;
        RGB color;
        Vec n, v, l;
        RGB direct, sky;
    };

    bool read(const std::string& line, Sample& s)
    {
        std::istringstream in(line);
        in >> std::ws;
        if (in.peek() == '-' || !(in >> s.id >> s.r >> s.m))
            return false;
        for (double& c : s.color)
            if (!(in >> c) || !(c >= 0 && c <= 1))
                return false;
        for (Vec* x : {&s.n,&s.v,&s.l})
        {
            if (!(in >> x->x >> x->y >> x->z))
                return false;
            const double d = std::sqrt(dot(*x,*x));
            if (!(std::abs(d-1) < 1e-6))
                return false;
            *x = {x->x/d,x->y/d,x->z/d};
        }
        for (RGB* source : {&s.direct,&s.sky})
            for (double& c : *source)
                if (!(in >> c) || !(std::isfinite(c) && c >= 0))
                    return false;
        in >> std::ws;
        return in.eof() && s.r >= 0 && s.r <= 1 && s.m >= 0 && s.m <= 1;
    }

    // Follow the 18 outgoing channels with A and B for view, light and mean
    // so dark channels cannot conceal a poorly resolved coefficient.
    using Result = std::array<double,24>;

    struct Integration
    {
        Nodes az, rad, views, meanAz, meanRad;
        std::map<double,Basis> means;
        std::map<std::pair<double,double>,Basis> rows;

        Integration(unsigned level, unsigned seed)
            : az(rule(level == 2 ? 1024 : 512,seed)),
              rad(rule(level == 0 ? 512 : 1024,seed+1)),
              views(rule(64,seed+2)),
              meanAz(rule(level == 2 ? 256 : 128,seed+3)),
              meanRad(rule(level == 0 ? 128 : 256,seed+4))
        {
            for (auto& [x,w] : views)
            {
                w *= 2*x;
                x *= x;
            }
        }

        Basis row(double r, double cosine)
        {
            auto [it,fresh] = rows.try_emplace({r,cosine});
            if (fresh)
                it->second = slopes(r,cosine,az,rad).basis;
            return it->second;
        }

        Result prediction(const Sample& s, bool enabled)
        {
            Result out{};
            const double v = std::min(1.,dot(s.n,s.v));
            if (v <= 0)
                return out;
            const double r = std::max(s.r,0.06);
            auto [it,fresh] = means.try_emplace(r);
            if (fresh)
                it->second = average(r,views,meanAz,meanRad);
            const Geometry g = geometry(s.n,s.n,s.v,s.l);
            const Basis mean = it->second, view = row(r,v);
            const Basis light = g.lit() ? row(r,g.l) : Basis{};
            const Basis weights = kernel(r,g.v,g.l,g.h,g.t);
            for (unsigned i=0; i<3; ++i)
            {
                if (g.lit())
                {
                    const Terms d = evaluate(s.color[i],s.m,weights,view,light,mean,enabled);
                    const double scale = s.direct[i]*g.l;
                    out[i] = d.ss*scale;
                    out[i+3] = d.ms*scale;
                    out[i+6] = d.diffuse*scale;
                }
                // Under constant radiance the single-scattering integral is
                // the view basis. The other lobes are affine in the incident
                // basis, so integrate by substituting its cosine mean and
                // multiplying those two terms by the cosine measure pi.
                const Terms e = evaluate(s.color[i],s.m,view,view,mean,mean,enabled);
                out[i+9] = e.ss*s.sky[i];
                out[i+12] = pi*e.ms*s.sky[i];
                out[i+15] = pi*e.diffuse*s.sky[i];
            }
            unsigned index = 18;
            for (Basis b : {view,light,mean})
            {
                out[index++] = b.a;
                out[index++] = b.b;
            }
            return out;
        }
    };
}

int main(int argc, char** argv)
{
    if (argc != 2)
        return 1;
    std::ifstream file(argv[1]);
    std::set<unsigned> ids;
    std::vector<Sample> samples;
    for (std::string line; std::getline(file,line); )
    {
        Sample s{};
        if (!read(line,s) || !ids.insert(s.id).second)
        {
            std::cerr << "Invalid furnace case on line " << samples.size()+1 << '\n';
            return 1;
        }
        samples.push_back(s);
    }
    if (!file.eof() || file.bad() || samples.empty())
        return 1;

    std::cout << std::setprecision(17) << "id,enabled";
    for (auto source : {"direct","env"})
        for (auto term : {"ss","ms","diffuse"})
            for (auto channel : {"r","g","b"})
                std::cout << ',' << source << '_' << term << '_' << channel;
    std::cout << ",delta_1,delta_2,replicate_delta,directional_samples,average_samples\n";
    Integration runs[2][3] = {{{0,7801},{1,7801},{2,7801}},{{0,8901},{1,8901},{2,8901}}};
    for (const Sample& s : samples)
        for (int mode : {0,1})
        {
            Result final[2];
            double delta[3]{};
            for (int replica : {0,1})
            {
                Result previous{};
                for (int level : {0,1,2})
                {
                    const Result current = runs[replica][level].prediction(s,mode);
                    for (unsigned i=0; i<current.size(); ++i)
                    {
                        if (!std::isfinite(current[i]) || current[i] < 0)
                            return 2;
                        if (level)
                            delta[level-1] = std::max(delta[level-1],std::abs(current[i]-previous[i]));
                    }
                    previous = current;
                }
                final[replica] = previous;
            }
            std::cout << s.id << ',' << mode;
            for (unsigned i=0; i<final[0].size(); ++i)
            {
                delta[2] = std::max(delta[2],std::abs(final[0][i]-final[1][i]));
                if (i < 18)
                    std::cout << ',' << std::midpoint(final[0][i],final[1][i]);
            }
            for (double x : delta)
                std::cout << ',' << x;
            std::cout << ',' << 1024*1024 << ',' << 64*256*256 << '\n';
            if (std::max({delta[0],delta[1],delta[2]}) >= 0.0005)
            {
                std::cerr << "Unresolved furnace case " << s.id << " mode " << mode << '\n';
                return 2;
            }
        }
    return std::cout.flush() ? 0 : 1;
}
