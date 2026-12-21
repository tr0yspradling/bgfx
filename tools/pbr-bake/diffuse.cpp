#include "diffuse.h"
#include "convolution.h"

namespace pbr_bake
{
    namespace
    {
        // Direction = (F + u U + v V)/sqrt(1+u²+v²). When all texel
        // centers of a tile face the receiver, the cosine integral is
        // linear in the three face-plane coefficients. Sum those moments
        // once. Where a tile crosses the horizon, clip each cosine instead.
        struct Moment
        {
            Vec3 light{};
            double mass=0;
            void add(Vec3 v,double w) { light+=v*w; mass+=w; }
            void add(const Moment& m,double w) { light+=m.light*w; mass+=m.mass*w; }
        };
        struct Tile
        {
            Moment center,column,row;
        };

        double coordinate(unsigned x,unsigned n)
        {
            return (2*x+1)/double(n)-1;
        }
    }

    bool bakeDiffuse(const Cube& source,unsigned workers,CubeLevel& result,std::string& reason)
    {
        if (!validChain(source))
        {
            reason="diffuse requires a finite canonical source chain";
            return false;
        }
        const CubeLevel& base=source.levels.front();
        const unsigned n=base.size;
        const unsigned block=std::min(16u,n);
        const unsigned count=n/block;
        std::vector<double> area(n*n);
        for (unsigned y=0;y<n;++y)
            for (unsigned x=0;x<n;++x)
            {
                const double u=coordinate(x,n),v=coordinate(y,n);
                area[n*y+x]=solidAngle(x,y,n)/std::sqrt(1+u*u+v*v);
            }

        std::vector<Tile> tiles(6*count*count);
        for (unsigned face=0;face<6;++face)
            for (unsigned y=0;y<n;++y)
                for (unsigned x=0;x<n;++x)
                {
                    Tile& tile=tiles[(face*count+y/block)*count+x/block];
                    const double w=area[y*n+x];
                    const Vec3 color=base.fetch(face,x,y);
                    tile.center.add(color,w);
                    tile.column.add(color,w*coordinate(x,n));
                    tile.row.add(color,w*coordinate(y,n));
                }

        return filterLevel(32,workers,[&](const Frame& frame)
        {
            Moment integral;
            for (unsigned face=0;face<6;++face)
            {
                const Vec3 normal=frame.n,axis=faceRay(face,0,0);
                const double a=dot(normal,axis);
                const double b=dot(normal,faceRay(face,1,0)-axis);
                const double c=dot(normal,faceRay(face,0,1)-axis);
                const double radius=(std::abs(b)+std::abs(c))*(block-1)/n;
                for (unsigned y=0;y<n;y+=block)
                    for (unsigned x=0;x<n;x+=block)
                    {
                        const double cosine=a+b*((2*x+block)/double(n)-1)+c*((2*y+block)/double(n)-1);
                        if (cosine+radius<=0)
                            continue;
                        if (cosine>radius)
                        {
                            const Tile& tile=tiles[(face*count+y/block)*count+x/block];
                            integral.add(tile.center,a);
                            integral.add(tile.column,b);
                            integral.add(tile.row,c);
                        }
                        else
                        {
                            for (unsigned j=y;j<y+block;++j)
                            {
                                const double row=a+c*coordinate(j,n);
                                for (unsigned i=x;i<x+block;++i)
                                {
                                    const double w=std::max(0.,row+b*coordinate(i,n));
                                    integral.add(base.fetch(face,i,j),area[j*n+i]*w);
                                }
                            }
                        }
                    }
            }
            // Discrete integral of the projected unit sky tends to pi.
            // The identical quadrature in the denominator preserves constants.
            return integral.light*(1/integral.mass);
        },result,reason);
    }
}
