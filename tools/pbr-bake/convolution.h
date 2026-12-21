// Linear angular filtering on the host. One worker owns each texel's
// complete reduction, so the sequence never depends on scheduling.
#pragma once
#include "cube.h"
#include <bit>
#include <thread>
#include <utility>

namespace pbr_bake
{
    struct Frame
    {
        Vec3 n,right,up;
        explicit Frame(Vec3 axis):n(axis)
        {
            const Vec3 a=std::abs(n.y)<.9 ? Vec3{0,1,0} : Vec3{0,0,1};
            right=unit(cross(a,n));
            up=cross(n,right);
        }
        Vec3 world(Vec3 v) const { return right*v.x+up*v.y+n*v.z; }
    };

    // Hammersley with seed zero. Place points at the midpoints of both
    // dyadic intervals, avoiding the pole and grazing endpoints.
    inline double azimuth(unsigned i,unsigned count)
    {
        double v=.5/count;
        for (double step=.5;i;i>>=1,step*=.5)
            v+=(i&1)*step;
        return v*(2*std::numbers::pi);
    }

    inline bool validChain(const Cube& source)
    {
        if (source.levels.empty())
            return false;
        unsigned edge=source.levels.front().size;
        if (!std::has_single_bit(edge) || edge>2048 || source.levels.size()!=size_t(std::bit_width(edge)))
            return false;
        for (const CubeLevel& level:source.levels)
        {
            if (level.size!=edge || level.pixels.size()!=6*edge*edge)
                return false;
            for (auto p:level.pixels)
                if (!physical(rgb(p)))
                    return false;
            edge>>=1;
        }
        return true;
    }

    inline double sourceLevel(Vec3 d,double footprint,unsigned edge)
    {
        // At projection d, the face-plane area element shrinks by
        // max(abs(d))^3 on the unit sphere. One texel covers 4/edge²
        // on the face plane. The source pyramid spans factors of four.
        const double a=std::max({std::abs(d.x),std::abs(d.y),std::abs(d.z)});
        const double ratio=footprint*(edge*edge*.25)/(a*a*a);
        return ratio<=1 ? 0 : .5*std::log2(ratio);
    }

    template <class F>
    bool filterLevel(unsigned edge,unsigned workers,F integrate,CubeLevel& out,std::string& error)
    {
        if (!edge || edge>2048 || !workers || workers>64)
        {
            error="invalid cube size or number of workers";
            return false;
        }
        CubeLevel dst;
        dst.size=edge;
        dst.pixels.resize(6*edge*edge);
        auto rows=[&](unsigned start)
        {
            for (unsigned row=start;row<6*edge;row+=workers)
            {
                const unsigned face=row/edge,y=row%edge;
                for (unsigned x=0;x<edge;++x)
                {
                    const auto normal=center(face,x,y,edge);
                    dst.pixels[dst.offset(face,x,y)]=packed(integrate(Frame(normal)));
                }
            }
        };
        std::vector<std::thread> jobs;
        for (unsigned i=1;i<workers;++i)
            jobs.emplace_back(rows,i);
        rows(0);
        for (auto& thread:jobs)
            thread.join();
        for (auto p:dst.pixels)
            if (!physical(rgb(p)))
            {
                error="invalid filtered radiance or zero sample weight";
                return false;
            }
        out=std::move(dst);
        error.clear();
        return true;
    }
}
