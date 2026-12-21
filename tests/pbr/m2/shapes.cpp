#include "../../../examples/58-pbr-materials/shapes.h"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <limits>
#include <map>

#define CHECK(expr) do { if (!(expr)) { std::fprintf(stderr, "line %d: %s\n", __LINE__, #expr); std::abort(); } } while (false)

namespace
{
    using Point = std::array<double, 3>;
    using Vertex = bgfx::pbr::SurfaceVertex;

    Point xyz(const Vertex& v)
    {
        return {v.position[0], v.position[1], v.position[2]};
    }

    bool outward(const Vertex& a, const Vertex& b, const Vertex& c)
    {
        Point u{}, v{};
        for (unsigned i = 0; i < 3; ++i)
        {
            u[i] = double(b.position[i]) - a.position[i];
            v[i] = double(c.position[i]) - a.position[i];
        }
        const Point n{u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0]};
        for (const auto* p : {&a,&b,&c})
            if (!(n[0]*p->normal[0] + n[1]*p->normal[1] + n[2]*p->normal[2] > 0))
                return false;
        return true;
    }

    bool closed(const shapes::Mesh& mesh, unsigned slices)
    {
        // Exact position matching catches even subpixel cracks at the seam.
        std::map<std::pair<Point,Point>, unsigned> edges;
        for (size_t i = 0; i < mesh.size(); i += 3)
        {
            if (!outward(mesh[i], mesh[i+1], mesh[i+2]))
                return false;
            for (unsigned j = 0; j < 3; ++j)
            {
                const auto& a = mesh[i+j];
                const auto& b = mesh[i+(j+1)%3];
                if (std::abs(a.uv[0] - b.uv[0]) > 1.0/slices + 1e-7)
                    return false;
                if (++edges[{xyz(a), xyz(b)}] != 1)
                    return false;
            }
        }
        for (const auto& entry : edges)
            if (!edges.contains({entry.first.second, entry.first.first}))
                return false;
        return true;
    }

    void checkSphere(unsigned slices, unsigned stacks)
    {
        const auto mesh = shapes::sphere(slices, stacks);
        CHECK(mesh.size() == 6u*slices*(stacks-1));
        CHECK(closed(mesh, slices));
        unsigned north = 0, south = 0;
        for (const auto& v : mesh)
        {
            const auto [x,y,z] = xyz(v);
            CHECK(std::abs(x*x+y*y+z*z-1) < 2e-7);
            for (unsigned i = 0; i < 3; ++i)
                CHECK(v.normal[i] == v.position[i]);
            for (float uv : v.uv)
                CHECK(uv >= 0 && uv <= 1);
            CHECK(std::abs(std::cos(3.141592653589793*v.uv[1])-y) < 2e-7);
            north += y == 1 && v.uv[1] == 0;
            south += y == -1 && v.uv[1] == 1;
        }
        CHECK(north == slices && south == slices);
        std::printf("sphere %u x %u: %zu vertices\n", slices, stacks, mesh.size());
    }

    void checkSweep(float width, float height, unsigned steps)
    {
        const auto mesh = shapes::sweep(width, height, steps);
        CHECK(mesh.size() == 6u*steps);
        bool top = false, bottom = false;
        for (size_t i = 0; i < mesh.size(); i += 3)
            CHECK(outward(mesh[i], mesh[i+1], mesh[i+2]));
        for (const auto& v : mesh)
        {
            const auto [x,y,z] = xyz(v);
            CHECK(std::abs(x) == width && z >= 0 && z <= height);
            CHECK(std::abs(std::hypot(y,z)/height - 1) < 2e-7);
            CHECK(v.normal[0] == 0 && std::abs(v.normal[1]-y/height) < 1e-7);
            CHECK(std::abs(v.normal[2]-z/height) < 1e-7);
            CHECK(v.uv[0] == (x < 0 ? 0.5 : 255.5)/256 && v.uv[1] == 0.5f);
            top |= y == height && z == 0;
            bottom |= y == -height && z == 0;
        }
        CHECK(top && bottom);
        std::printf("sweep %u: %zu vertices\n", steps, mesh.size());
    }
}

int main()
{
    checkSphere(3,2);
    checkSphere(7,5);
    checkSphere(96,48);
    checkSphere(192,96);
    checkSweep(1,1,2);
    checkSweep(3.25f,1.75f,13);
    checkSweep(260,42,96);
    CHECK(shapes::sphere(2,4).empty() && shapes::sphere(8,1).empty());
    CHECK(shapes::sphere(UINT32_MAX,UINT32_MAX).empty());
    CHECK(shapes::sweep(1,1,1).empty() && shapes::sweep(1,1,UINT32_MAX).empty());
    CHECK(shapes::sweep(1,std::numeric_limits<float>::denorm_min(),96).empty());
    for (float bad : {0.f,-1.f,std::numeric_limits<float>::infinity(),std::numeric_limits<float>::quiet_NaN()})
        CHECK(shapes::sweep(bad,1,4).empty() && shapes::sweep(1,bad,4).empty());
    auto mesh = shapes::sphere(8,4);
    std::swap(mesh[1],mesh[2]);
    CHECK(!closed(mesh,8));
    mesh[1] = mesh[2];
    CHECK(!closed(mesh,8));
    mesh = shapes::sphere(8,4);
    mesh[0].uv[0] = mesh[1].uv[0] < .5f ? 1.f : 0.f;
    CHECK(!closed(mesh,8));
    mesh = shapes::sphere(8,4);
    mesh[0].position[0] += 1e-6f;
    CHECK(!closed(mesh,8));
}
