#pragma once

#include "shapes.h"
#include <algorithm>

namespace shapes
{
    inline Mesh block()
    {
        // An eccentric circular opening blends into a softly squared
        // outer contour. A second superellipse rolls the front and back.
        const auto position = [](double a, double b) {
            const auto radial = [](double x,double y,double exponent) {
                return std::pow(std::pow(std::abs(x),exponent)+std::pow(std::abs(y),exponent),
                                -1.0/exponent);
            };
            const double ca=std::cos(a), sa=std::sin(a), cb=std::cos(b), sb=std::sin(b);
            const double profile=radial(cb,sb,3.05);
            const double t=.5+.5*cb*profile;
            const double radius=.453*(1-t)+radial(ca,sa,4.3)*t;
            const double x=radius*ca-.10*(1-t), y=radius*sa+.06*(1-t), z=.405*sb*profile;
            // Rotate in 3D so the aperture, top and side roll are visible.
            constexpr double yaw=-.49, pitch=.37, roll=-.22;
            const double u=x*std::cos(yaw)+z*std::sin(yaw);
            const double v=z*std::cos(yaw)-x*std::sin(yaw);
            const double h=y*std::cos(pitch)-v*std::sin(pitch);
            struct P { double x,y,z; };
            return P{u*std::cos(roll)-h*std::sin(roll), h*std::cos(roll)+u*std::sin(roll),
                     v*std::cos(pitch)+y*std::sin(pitch)};
        };
        constexpr unsigned slices=240, rows=112;
        static_assert(slices*rows<=maxCells);
        constexpr double turn=2*std::numbers::pi, step=1.e-5;
        Mesh grid;
        grid.reserve(slices*rows);
        double limit=0;
        for (unsigned i=0; i<slices; ++i)
        for (unsigned j=0; j<rows; ++j)
        {
            const double a=i*turn/slices, b=j*turn/rows;
            const auto p=position(a,b);
            const auto left=position(a-step,b), right=position(a+step,b);
            const auto low=position(a,b-step), high=position(a,b+step);
            const double x=right.x-left.x, y=right.y-left.y, z=right.z-left.z;
            const double u=high.x-low.x, v=high.y-low.y, w=high.z-low.z;
            const double nx=y*w-z*v, ny=z*u-x*w, nz=x*v-y*u;
            const double length=std::sqrt(nx*nx+ny*ny+nz*nz);
            limit=std::max({limit,std::abs(p.x),std::abs(p.y)});
            grid.push_back({{float(p.x),float(p.y),float(p.z)},
                            {float(nx/length),float(ny/length),float(nz/length)},
                            {float(i)/slices,float(j)/rows}});
        }
        Mesh result;
        result.reserve(6*slices*rows);
        const auto vertex = [&](unsigned i,unsigned j) {
            auto v=grid[(i%slices)*rows+j%rows];
            if (i==slices) v.uv[0]=1;
            if (j==rows) v.uv[1]=1;
            for (auto& x : v.position) x/=float(limit);
            return v;
        };
        for (unsigned i=0; i<slices; ++i)
        for (unsigned j=0; j<rows; ++j)
        {
            const auto b=vertex(i+1,j),c=vertex(i,j+1);
            result.insert(result.end(),{vertex(i,j),b,c, c,b,vertex(i+1,j+1)});
        }
        return result;
    }
}
