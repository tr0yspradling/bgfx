#include "../../../examples/58-pbr-materials/block.h"
#include <array>
#include <cstdio>
#include <set>

namespace
{
    using V = std::array<float,3>;
    bool valid(const shapes::Mesh& mesh)
    {
        if (mesh.empty() || mesh.size()%6)
            return false;
        std::set<std::pair<V,V>> edges;
        double radius = 2;
        float extent = 0;
        for (size_t i=0; i<mesh.size(); i+=3)
        {
            V points[3];
            for (unsigned j=0;j<3;++j)
            {
                const auto& v = mesh[i+j];
                const auto& n = v.normal;
                const auto& p = v.position;
                if (!(std::abs(n[0]*n[0]+n[1]*n[1]+n[2]*n[2]-1) < 1.e-6f))
                    return false;
                for (float u : v.uv)
                    if (!(u >= 0 && u <= 1))
                        return false;
                points[j]={p[0],p[1],p[2]};
                for (float a : points[j])
                    if (!(std::abs(a) <= 1.01))
                        return false;
                radius=std::min(radius,std::hypot(double(p[0]),p[1]));
                extent=std::max(extent,std::max(std::abs(p[0]),std::abs(p[1])));
            }
            for (int j=0; j<3; ++j)
            {
                const auto& o=points[j];
                const auto& a=points[(j+1)%3];
                const auto& b=points[(j+2)%3];
                const auto& n=mesh[i+j].normal;
                if (!edges.emplace(o,a).second)
                    return false;
                double det=0;
                for (unsigned k=0; k<3; ++k)
                {
                    const auto u=(k+1)%3, v=(k+2)%3;
                    det+=n[k]*((a[u]-o[u])*(b[v]-o[v])-(a[v]-o[v])*(b[u]-o[u]));
                }
                if (!(det>0))
                    return false;
            }
        }
        for (const auto& [a,b] : edges)
            if (!edges.contains({b,a}))
                return false;
        return extent==1 && radius>.11 && radius<.37;
    }
}

int main()
{
    auto mesh=shapes::block();
    if (!valid(mesh))
        return 1;
    std::printf("%zu triangles, closed ring\n",mesh.size()/3);
    std::swap(mesh[1],mesh[2]);
    if (valid(mesh))
        return 2;
    std::swap(mesh[1],mesh[2]);
    const auto v=mesh[0];
    mesh[0].normal[0]=3;
    if (valid(mesh))
        return 3;
    mesh[0]=v;
    mesh.resize(mesh.size()-6);
    return valid(mesh) ? 4 : 0;
}
