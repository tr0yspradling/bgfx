#include "../../../examples/58-pbr-materials/porcelain.h"
#include <algorithm>
#include <array>
#include <cstdio>
#include <limits>
#include <map>
#include <set>

namespace
{
    using Point = std::array<double,3>;

    Point point(const float* p)
    {
        return {p[0], p[1], p[2]};
    }

    double dot(Point a, Point b)
    {
        return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
    }

    bool valid(const shapes::Mesh& mesh, bool report = false)
    {
        if (mesh.empty() || mesh.size()%3)
            return false;
        std::set<std::pair<Point,Point>> edges;
        std::map<Point,Point> normals;
        double volume6 = 0;
        Point low{}, high{};
        for (size_t i = 0; i < mesh.size(); i += 3)
        {
            Point p[3];
            for (unsigned j = 0; j < 3; ++j)
            {
                const auto& v = mesh[i+j];
                p[j] = point(v.position);
                const Point n = point(v.normal);
                if (!(std::abs(dot(n,n)-1) < 1e-5))
                    return false;
                for (float uv : v.uv)
                    if (!(uv >= 0 && uv <= 1))
                        return false;
                for (unsigned k = 0; k < 3; ++k)
                {
                    if (!std::isfinite(p[j][k]))
                        return false;
                    low[k] = std::min(low[k],p[j][k]);
                    high[k] = std::max(high[k],p[j][k]);
                }
                if (normals.emplace(p[j],n).first->second != n)
                    return false;
            }
            Point a{}, b{};
            for (unsigned j = 0; j < 3; ++j)
            {
                if (!edges.emplace(p[j],p[(j+1)%3]).second)
                    return false;
                a[j] = p[1][j]-p[0][j];
                b[j] = p[2][j]-p[0][j];
            }
            const Point face{a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]};
            for (unsigned j = 0; j < 3; ++j)
                if (!(dot(face, point(mesh[i+j].normal)) > 0))
                    return false;
            volume6 += dot(face,p[0]);
        }
        for (const auto& [a,b] : edges)
            if (!edges.contains({b,a}))
                return false;
        if (report)
            std::printf("%zu triangles, volume %.5f, bounds [%f,%f] [%f,%f] [%f,%f]\n",
                mesh.size()/3,volume6/6,low[0],high[0],low[1],high[1],low[2],high[2]);
        return volume6 > 0 && normals.size()+mesh.size()/3 == edges.size()/2+2
            && low[0] >= -1 && low[0] <= -.8 && high[0] >= .8 && high[0] <= 1
            && std::abs(low[0]+high[0]) < .02
            && std::abs(low[1]+1) < 1e-6 && std::abs(high[1]-1) < 1e-6
            && low[2] >= -1.2 && high[2] <= 1.2;
    }
}

int main()
{
    auto mesh = shapes::porcelain();
    if (!valid(mesh,true))
        return 1;
    std::swap(mesh[0],mesh[1]);
    if (valid(mesh))
        return 2;
    std::swap(mesh[0],mesh[1]);
    const auto saved = mesh[0];
    mesh[0].normal[0] = std::numeric_limits<float>::quiet_NaN();
    if (valid(mesh))
        return 3;
    mesh[0] = saved;
    mesh[0].uv[1] = 1.01f;
    if (valid(mesh))
        return 4;
    mesh[0] = saved;
    mesh[0].position[0] += 1e-6f;
    if (valid(mesh))
        return 5;
    mesh[0] = saved;
    mesh.resize(mesh.size()-3);
    return valid(mesh) ? 6 : 0;
}
