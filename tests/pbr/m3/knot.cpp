#include "../../../examples/58-pbr-materials/knot.h"
#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>

#define CHECK(expr) do { if (!(expr)) { std::fprintf(stderr, "line %d: %s\n", __LINE__, #expr); std::abort(); } } while (false)

namespace
{
    using Point = std::array<double,3>;
    using Vertex = shapes::Mesh::value_type;
    constexpr unsigned rings = 480, sides = 80;

    Point position(const Vertex& v) { return {v.position[0],v.position[1],v.position[2]}; }
    Point normal(const Vertex& v) { return {v.normal[0],v.normal[1],v.normal[2]}; }
    Point operator-(Point a, Point b) { return {a[0]-b[0],a[1]-b[1],a[2]-b[2]}; }
    double dot(Point a, Point b) { return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]; }
    Point cross(Point a, Point b)
    {
        return {a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]};
    }

    const Vertex& at(const shapes::Mesh& mesh, unsigned i, unsigned j)
    {
        return mesh[6*((i%rings)*sides+j%sides)];
    }

    bool closed(const shapes::Mesh& mesh)
    {
        if (mesh.size() != 6*rings*sides)
            return false;
        Point lo{2,2,2}, hi{-2,-2,-2};
        for (unsigned i = 0; i < rings; ++i)
        for (unsigned j = 0; j < sides; ++j)
        {
            // Every triangle must match the periodic grid, including both seams.
            const Vertex* cell = &at(mesh,i,j);
            unsigned k = 0;
            for (unsigned corner : {0,1,2,2,1,3})
            {
                const unsigned u = i+corner/2, v = j+corner%2;
                const auto& a = cell[k++];
                const auto& b = at(mesh,u,v);
                const auto p = position(a), n = normal(a);
                if (p != position(b) || n != normal(b) || !(std::abs(dot(n,n)-1) < 1e-5)
                ||  a.uv[0] != float(u)/rings || a.uv[1] != float(v)/sides)
                    return false;
                for (unsigned d = 0; d < 3; ++d)
                {
                    lo[d] = std::min(lo[d],p[d]);
                    hi[d] = std::max(hi[d],p[d]);
                }
            }
            for (unsigned t : {0,3})
            {
                const auto p = position(cell[t]);
                const auto face = cross(position(cell[t+1])-p,position(cell[t+2])-p);
                for (unsigned l = t; l < t+3; ++l)
                    if (!(dot(face,normal(cell[l])) > .99*std::sqrt(dot(face,face))))
                        return false;
            }
        }
        return std::abs(lo[0]+hi[0]) < 1e-5 && std::abs(lo[1]+hi[1]) < 1e-5
            && std::min(hi[0],hi[1]) >= .84 && std::abs(std::max(hi[0],hi[1])-1) < 1e-5
            && lo[2] >= -1.2 && hi[2] <= 1.2;
    }

    bool separated(const shapes::Mesh& mesh)
    {
        // Bound each strip by a ball containing both end rings. Nearby strips
        // overlap in this bound, so also test the separating plane at each ring.
        struct Strip { Point center, axis; double radius; };
        std::array<Strip,rings> strips{};
        for (unsigned i = 0; i < rings; ++i)
        {
            auto& s = strips[i];
            const auto a = position(at(mesh,i,0)), b = position(at(mesh,i,sides/2));
            for (unsigned d = 0; d < 3; ++d)
                s.center[d] = (a[d]+b[d])*.5;
            s.axis = cross(normal(at(mesh,i,0)),normal(at(mesh,i,sides/4)));
            for (unsigned j = 0; j < sides; ++j)
            for (unsigned r : {i,i+1})
            {
                const auto delta = position(at(mesh,r,j))-s.center;
                s.radius = std::max(s.radius,std::sqrt(dot(delta,delta)));
            }
        }
        for (unsigned i = 0; i < rings; ++i)
        for (unsigned offset = 1; offset <= rings/2; ++offset)
        {
            const auto& a = strips[i];
            const auto& b = strips[(i+offset)%rings];
            const auto delta = b.center-a.center;
            if (dot(delta,delta) > (a.radius+b.radius)*(a.radius+b.radius))
                continue;
            const auto& plane = strips[(i+1)%rings];
            for (unsigned j = 0; j < sides; ++j)
            for (unsigned r : {i,i+1,i+offset,i+offset+1})
            {
                const double h = dot(position(at(mesh,r,j))-plane.center,plane.axis);
                if (!(r == i ? h < -1e-5 : r == i+1 ? std::abs(h) < 1e-6 : h > 1e-5))
                    return false;
            }
        }
        return true;
    }
}

int main()
{
    auto mesh = shapes::knot();
    CHECK(closed(mesh));
    CHECK(separated(mesh));
    std::swap(mesh[1],mesh[2]);
    CHECK(!closed(mesh));
    std::swap(mesh[1],mesh[2]);
    mesh.back().normal[0] += .01f;
    CHECK(!closed(mesh));
    mesh.back() = mesh.front();
    mesh.back().uv[0] = mesh.back().uv[1] = 1;
    mesh.back().position[0] += 1e-6f;
    CHECK(!closed(mesh));
    mesh.back().position[0] = mesh.front().position[0];
    CHECK(closed(mesh));
    // Superimpose two distant rings, keeping their circular cross sections.
    std::copy_n(mesh.begin(),6*sides,mesh.begin()+6*sides*(rings/2));
    CHECK(!separated(mesh));
    std::printf("trefoil: %zu vertices, periodic seams, bounds, winding, normals and strip separation passed\n",mesh.size());
}
