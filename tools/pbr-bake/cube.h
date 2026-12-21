// Scene-linear radiance. Canonical right-handed +Y up, panorama center +Z.
#pragma once
#include "panorama.h"
#include <algorithm>
#include <cmath>
#include <numbers>

namespace pbr_bake
{
    struct Vec3
    {
        double x,y,z;
        Vec3 operator+(Vec3 v) const { return {x+v.x,y+v.y,z+v.z}; }
        Vec3 operator-(Vec3 v) const { return {x-v.x,y-v.y,z-v.z}; }
        Vec3 operator*(double t) const { return {x*t,y*t,z*t}; }
        Vec3& operator+=(Vec3 v) { x+=v.x; y+=v.y; z+=v.z; return *this; }
    };
    inline double dot(Vec3 a,Vec3 b) { return a.x*b.x+a.y*b.y+a.z*b.z; }
    inline Vec3 cross(Vec3 a,Vec3 b) { return {a.y*b.z-a.z*b.y,a.z*b.x-a.x*b.z,a.x*b.y-a.y*b.x}; }
    inline Vec3 unit(Vec3 v) { return v*(1/std::sqrt(dot(v,v))); }
    inline Vec3 rgb(Pixel p) { return {p.r,p.g,p.b}; }
    inline Vec3 mix(Vec3 a,Vec3 b,double k) { return a*(1-k)+b*k; }
    inline Pixel packed(Vec3 v) { return {float(v.x),float(v.y),float(v.z)}; }
    inline bool physical(Vec3 v)
    {
        return v.x>=0 && v.y>=0 && v.z>=0 && std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z);
    }

    struct CubeLevel
    {
        unsigned size=0;
        std::vector<Pixel> pixels;
        unsigned offset(unsigned face,unsigned x,unsigned y) const { return (face*size+y)*size+x; }
        Vec3 fetch(unsigned face,unsigned x,unsigned y) const { return rgb(pixels[offset(face,x,y)]); }
    };

    struct Cube { std::vector<CubeLevel> levels; };
    struct FacePoint { unsigned face; double u,v; };

    // u and v increase to the right and down on the face plane, in [-1,1].
    inline Vec3 faceRay(unsigned face,double u,double v)
    {
        switch (face)
        {
            case 0: return { 1,-v,-u};
            case 1: return {-1,-v, u};
            case 2: return { u, 1, v};
            case 3: return { u,-1,-v};
            case 4: return { u,-v, 1};
            default:return {-u,-v,-1};
        }
    }

    inline Vec3 center(unsigned face,unsigned x,unsigned y,unsigned size)
    {
        return unit(faceRay(face,(2*x+1)/double(size)-1,(2*y+1)/double(size)-1));
    }

    // Nonzero rays. A tie selects X before Y before Z.
    inline FacePoint project(Vec3 d)
    {
        const double x=std::abs(d.x),y=std::abs(d.y),z=std::abs(d.z);
        if (x>=y && x>=z)
            return {d.x>0 ? 0u:1u,-d.z/d.x,-d.y/x};
        if (y>=z)
            return {d.y>0 ? 2u:3u,d.x/y,d.z/d.y};
        return {d.z>0 ? 4u:5u,d.x/d.z,-d.y/z};
    }

    // Prevalidated nonempty chain and finite directions. The panorama
    // requires a unit vector. A cube projection accepts any nonzero length.
    Vec3 lookup(const Panorama& p,Vec3 d);
    double solidAngle(unsigned x,unsigned y,unsigned size);
    bool buildCube(const Panorama& p,unsigned edge,Cube& out,std::string& reason);

    // Fetching beyond one edge selects the corresponding neighboring texel.
    // For the missing diagonal at a vertex, a single face would bias the
    // reconstructed value. Use all three incident corners with equal weight.
    Vec3 boundaryTap(const CubeLevel& level,unsigned face,int x,int y);
    inline Vec3 sample(const CubeLevel& level,Vec3 d)
    {
        const auto pos=project(d);
        const double u=(1+pos.u)*(.5*level.size)-.5;
        const double v=(1+pos.v)*(.5*level.size)-.5;
        const int x=int(std::floor(u)),y=int(std::floor(v));
        const double t=u-x,s=v-y;
        if (unsigned(x)<level.size-1 && unsigned(y)<level.size-1)
        {
            const auto a=&level.pixels[level.offset(pos.face,x,y)];
            const auto b=a+level.size;
            return mix(mix(rgb(a[0]),rgb(a[1]),t),mix(rgb(b[0]),rgb(b[1]),t),s);
        }
        auto get=[&](int i,int j){ return boundaryTap(level,pos.face,i,j); };
        return mix(mix(get(x,y),get(x+1,y),t),mix(get(x,y+1),get(x+1,y+1),t),s);
    }

    inline Vec3 sample(const Cube& cube,Vec3 d,double lod)
    {
        const auto& levels=cube.levels;
        if (lod<=0)
            return sample(levels.front(),d);
        if (lod>=levels.size()-1)
            return sample(levels.back(),d);
        const unsigned j=unsigned(lod);
        return mix(sample(levels[j],d),sample(levels[j+1],d),lod-j);
    }
}
