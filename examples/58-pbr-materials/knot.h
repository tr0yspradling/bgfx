#pragma once

#include "shapes.h"
#include <algorithm>

namespace shapes
{
    inline Mesh knot()
    {
        constexpr unsigned rings = 480, sides = 80;
        constexpr double turn = 2*std::numbers::pi;
        constexpr double radius = .596;
        static_assert(rings*sides <= maxCells);

        // Counter-rotating circles trace three lobes. Lift alternating
        // strands through the crossings and tip the upper lobe to the right.
        Mesh grid;
        grid.reserve(rings*sides);
        double left = 10, right = -10, bottom = 10, top = -10;
        for (unsigned i = 0; i < rings; ++i)
        {
            const double t = turn*i/rings;
            const double a = 1.42+t, b = 1.42-2*t;
            const double x = 1.02*std::cos(a)+2*std::cos(b);
            const double y = 1.02*std::sin(a)+2*std::sin(b);
            const double z = 1.22*std::sin(3*t);
            const double dx = -1.02*std::sin(a)+4*std::sin(b);
            const double dy = 1.02*std::cos(a)-4*std::cos(b);
            const double dz = 3*1.22*std::cos(3*t);

            // The planar speed is always positive. Use the planar left
            // normal and tangent cross normal as a periodic frame.
            const double speed = std::hypot(dx,dy);
            const double length = std::hypot(speed,dz);
            const double tx = dx/speed, ty = dy/speed;
            for (unsigned j = 0; j < sides; ++j)
            {
                const double c = std::cos(turn*j/sides), s = std::sin(turn*j/sides);
                const double nx = -ty*c-tx*dz/length*s;
                const double ny =  tx*c-ty*dz/length*s;
                const double nz = speed/length*s;
                const double px = x+radius*nx, py = y+radius*ny;
                left = std::min(left,px);
                right = std::max(right,px);
                bottom = std::min(bottom,py);
                top = std::max(top,py);
                grid.push_back({{float(px),float(py),float(z+radius*nz)},
                    {float(nx),float(ny),float(nz)}, {float(i)/rings,float(j)/sides}});
            }
        }
        const double scale = 2/std::max(right-left,top-bottom);
        for (auto& v : grid)
        {
            v.position[0] = float((v.position[0]-(left+right)*.5)*scale);
            v.position[1] = float((v.position[1]-(bottom+top)*.5)*scale);
            v.position[2] = float(v.position[2]*scale);
        }

        Mesh mesh;
        mesh.reserve(6*rings*sides);
        const auto vertex = [&](unsigned i, unsigned j) {
            auto v = grid[(i%rings)*sides+j%sides];
            if (i == rings) v.uv[0] = 1;
            if (j == sides) v.uv[1] = 1;
            return v;
        };
        for (unsigned i = 0; i < rings; ++i)
        for (unsigned j = 0; j < sides; ++j)
        {
            const auto a = vertex(i,j+1), b = vertex(i+1,j);
            mesh.insert(mesh.end(), {vertex(i,j),a,b, b,a,vertex(i+1,j+1)});
        }
        return mesh;
    }
}
