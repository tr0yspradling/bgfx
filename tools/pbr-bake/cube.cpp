#include "cube.h"
#include <bit>
#include <utility>

namespace pbr_bake
{
    Vec3 lookup(const Panorama& p,Vec3 d)
    {
        constexpr double pi=std::numbers::pi;
        const double angle=(d.x==0 && d.z==0) ? 0 : std::atan2(d.x,d.z);
        const double u=(.5+angle/(2*pi))*p.width-.5;
        const double v=std::acos(std::clamp(d.y,-1.,1.))*(p.height/pi)-.5;
        const int x=int(std::floor(u)),y=int(std::floor(v));
        const unsigned left=unsigned(x+int(p.width))%p.width;
        const unsigned right=(left+1)%p.width;
        auto row=[&](int j)
        {
            const Pixel* a=p.pixels.data()+std::clamp(j,0,int(p.height)-1)*p.width;
            return mix(rgb(a[left]),rgb(a[right]),u-x);
        };
        return mix(row(y),row(y+1),v-y);
    }

    Vec3 boundaryTap(const CubeLevel& level,unsigned face,int x,int y)
    {
        const int n=int(level.size);
        const int i=std::clamp(x,0,n-1),j=std::clamp(y,0,n-1);
        if (i==x && j==y)
            return level.fetch(face,x,y);

        auto adjacent=[&](int a,int b)
        {
            const auto other=project(faceRay(face,(2*a+1)/double(n)-1,(2*b+1)/double(n)-1));
            auto nearest=[n](double t){ return std::clamp(int((1+t)*(.5*n)),0,n-1); };
            return level.fetch(other.face,nearest(other.u),nearest(other.v));
        };
        if (i!=x && j!=y)
            return (level.fetch(face,i,j)+adjacent(x,j)+adjacent(i,y))*(1./3.);
        return adjacent(x,y);
    }

    // Integral of (1+u²+v²)^(-3/2) over a rectangular face-plane footprint.
    double solidAngle(unsigned x,unsigned y,unsigned size)
    {
        auto area=[size](unsigned i,unsigned j)
        {
            const double u=double(2*i)/size-1,v=double(2*j)/size-1;
            return std::atan2(u*v,std::sqrt(1+u*u+v*v));
        };
        return area(x,y)+area(x+1,y+1)-area(x+1,y)-area(x,y+1);
    }

    bool buildCube(const Panorama& p,unsigned edge,Cube& out,std::string& reason)
    {
        if (!std::has_single_bit(edge) || edge>2048 || p.height==0 || p.height>2048
        ||  p.width!=2*p.height || p.pixels.size()!=size_t(p.width)*p.height)
        {
            reason="expected a 2:1 panorama through 4096 by 2048 and power-of-two face through 2048";
            return false;
        }
        for (auto value:p.pixels)
        {
            if (!physical(rgb(value)))
            {
                reason="source must contain finite, nonnegative RGB";
                return false;
            }
        }
        Cube next;
        next.levels.resize(std::bit_width(edge));
        auto& base=next.levels[0];
        base.size=edge;
        base.pixels.resize(6*edge*edge);
        for (unsigned f=0;f<6;++f)
            for (unsigned y=0;y<edge;++y)
                for (unsigned x=0;x<edge;++x)
                    base.pixels[base.offset(f,x,y)]=packed(lookup(p,center(f,x,y,edge)));

        for (unsigned k=1;k<next.levels.size();++k)
        {
            auto& dst=next.levels[k];
            const auto& src=next.levels[k-1];
            const unsigned n=dst.size=src.size/2;
            dst.pixels.resize(6*n*n);
            for (unsigned y=0;y<n;++y)
                for (unsigned x=0;x<n;++x)
                {
                    double total=0;
                    Vec3 sum[6]{};
                    for (unsigned j=2*y;j<2*y+2;++j)
                        for (unsigned i=2*x;i<2*x+2;++i)
                        {
                            const double area=solidAngle(i,j,src.size);
                            total+=area;
                            for (unsigned f=0;f<6;++f)
                                sum[f]+=src.fetch(f,i,j)*area;
                        }
                    for (unsigned f=0;f<6;++f)
                        dst.pixels[dst.offset(f,x,y)]=packed(sum[f]*(1/total));
                }
        }
        out=std::move(next);
        reason.clear();
        return true;
    }
}
