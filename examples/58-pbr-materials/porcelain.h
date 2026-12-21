#pragma once

#include "shapes.h"
#include <algorithm>
#include <iterator>

namespace shapes
{
    inline Mesh porcelain()
    {
        // Cubic meridian, traced from inside the bowl over the rolled lip
        // and down to the foot. The third coordinate molds the ribs.
        struct Knot { double radius, height, relief; };
        struct Span { Knot a, b, c, d; unsigned steps; };
        constexpr Span profile[] = {
            {{0,-.89,0}, {.53,-.89,0}, {.79,-.77,0}, {.79,-.30,0}, 12},
            {{.79,-.30,0}, {.79,.31,0}, {.265,.51,0}, {.265,.85,0}, 18},
            {{.265,.85,0}, {.265,.91,0}, {.280,.98,0}, {.31,.98,0}, 6},
            {{.31,.98,0}, {.36,.98,0}, {.33,.92,0}, {.33,.85,0}, 7},
            {{.33,.85,0}, {.33,.56,0}, {.90,.36,.035}, {.90,-.30,.035}, 32},
            {{.90,-.30,.035}, {.90,-.76,.035}, {.60,-.98,0}, {.32,-.98,0}, 20},
            {{.32,-.98,0}, {.24,-.98,0}, {.12,-.98,0}, {0,-.98,0}, 1},
        };
        constexpr unsigned ribs = 22, slices = ribs*20;
        unsigned rows = 0;
        for (const auto& span : profile)
            rows += span.steps;

        Mesh mesh;
        mesh.reserve(6*slices*(rows-1));
        constexpr double pitch = .29;
        const double cp = std::cos(pitch), sp = std::sin(pitch);
        const auto pole = [=](float u, bool foot) {
            const double y = foot ? profile[std::size(profile)-1].d.height : profile[0].a.height;
            const double sign = foot ? -1 : 1;
            return Mesh::value_type{
                {float(.04*y*y),float(cp*y),float(sp*y)},
                {0,float(cp*sign),float(sp*sign)}, {u,float(foot)}
            };
        };
        double bottom = 0, top = 0;
        Mesh previous(slices+1), current(slices+1);
        unsigned row = 0;
        for (const auto& span : profile)
        {
            for (unsigned step = 1; step <= span.steps; ++step)
            {
                if (++row == rows)
                    break;
                const double t = double(step)/span.steps, s = 1-t;
                const auto cubic = [=](double a, double b, double c, double d) {
                    return s*s*s*a + 3*s*t*(s*b+t*c) + t*t*t*d;
                };
                const auto slope = [=](double a, double b, double c, double d) {
                    return 3*(s*s*(b-a)+2*s*t*(c-b)+t*t*(d-c));
                };
                const auto& [a,b,c,d,count] = span;
                const double r = cubic(a.radius,b.radius,c.radius,d.radius);
                const double y = cubic(a.height,b.height,c.height,d.height);
                const double w = cubic(a.relief,b.relief,c.relief,d.relief);
                const double dr = slope(a.radius,b.radius,c.radius,d.radius);
                const double dy = slope(a.height,b.height,c.height,d.height);
                const double dw = slope(a.relief,b.relief,c.relief,d.relief);
                // Follow each crest with a column of vertices. Ease the
                // turn at the ends, with a slight lean toward the mouth.
                const double twist = .50*y-.12*y*y*y;
                const double turn = (.50-.36*y*y)*dy;
                for (unsigned i = 0; i < slices; ++i)
                {
                    const double u = double(i)/slices;
                    const double angle = (2*u-1)*std::numbers::pi;
                    const double x = std::sin(angle+twist), z = std::cos(angle+twist);
                    const double h = std::cos(ribs*angle);
                    const double fold = h-.20*(2*h*h-1);
                    const double radius = r+w*fold;
                    const double angular = -w*ribs*std::sin(ribs*angle)*(1-.80*h);
                    // Cross the meridian and angular derivatives in the
                    // rotating cylindrical basis, then pitch into view.
                    const double tangent = dy*angular/radius;
                    const double nx = -dy*x+tangent*z, nz = -dy*z-tangent*x;
                    const double ny = dr+dw*fold-angular*turn-.08*y*nx;
                    const double length = std::sqrt(nx*nx+ny*ny+nz*nz);
                    const double height = cp*y-sp*radius*z;
                    bottom = std::min(bottom,height);
                    top = std::max(top,height);
                    current[i] = {
                        {float(radius*x+.04*y*y),float(height),float(sp*y+cp*radius*z)},
                        {float(nx/length),float((cp*ny-sp*nz)/length),float((sp*ny+cp*nz)/length)},
                        {float(u),float(row)/rows}
                    };
                }
                current[slices] = current[0];
                current[slices].uv[0] = 1;
                for (unsigned i = 0; i < slices; ++i)
                {
                    const float middle = float((i+.5)/slices);
                    if (row == 1)
                        mesh.insert(mesh.end(), {pole(middle,false),current[i],current[i+1]});
                    else
                        mesh.insert(mesh.end(), {previous[i],current[i],previous[i+1],
                            previous[i+1],current[i],current[i+1]});
                    if (row == rows-1)
                        mesh.insert(mesh.end(), {current[i],pole(middle,true),current[i+1]});
                }
                current.swap(previous);
            }
        }
        const double scale = 2/(top-bottom);
        for (auto& v : mesh)
        {
            v.position[1] -= float((top+bottom)/2);
            for (float& p : v.position)
                p *= float(scale);
        }
        return mesh;
    }
}
