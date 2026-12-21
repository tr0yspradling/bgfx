// Exercise the public material and sampled-channel surface before any GPU work.
#if defined(PBR_MATERIAL_PACKAGE)
#   include <bgfx/pbr.h>
#   include <cstdio>
#   include <cstdlib>
#   define CHECK(expr) do { if (!(expr)) std::abort(); } while (false)
#else
#   include "../m1/mock_device.h"
#endif
#include <cmath>
#include <limits>
#include <utility>

namespace
{
    using namespace bgfx::pbr;

    void sample(const char* label, const Material& material, const MaterialTexels& texels)
    {
        MaterialInputs result{};
        CHECK(evaluateMaterial(material,texels,result) == ValidationStatus::Ok);
        std::printf("%s",label);
        for (float x : result.baseColor)
            std::printf(",%.9g",x);
        std::printf(",%.9g,%.9g,%.9g,%.9g",result.metallic,result.roughness,
                    result.effectiveRoughness,result.ggxAlpha);
        for (float x : result.normal)
            std::printf(",%.9g",x);
        std::puts("");
    }

    void invalid(const Material& material, const MaterialTexels& texels)
    {
        MaterialInputs result{};
        result.metallic = 17;
        CHECK(evaluateMaterial(material,texels,result) == ValidationStatus::InvalidResource);
        CHECK(result.metallic == 17);
    }
}

int main()
{
    using namespace bgfx::pbr;
    static_assert(kInterfaceRevision == 6);
    sample("opaque",{}, {});
    Material m{{0.8f,0.6f,0.4f,0.2f},0.8f,0.5f};
    MaterialTexels t{{0.5f,0.04045f,0.02f,0.75f},{0.12f,0.26f,0.85f,0.91f},{0,3,4}};
    sample("mixed",m,t);
    const auto a=m;
    m.metallic=0;
    m.roughness=0;
    sample("dielectric",m,{});
    m.roughness=0.05999f;
    sample("low",m,{});
    m.roughness=0.06f;
    sample("at",m,{});
    m.roughness=0.06001f;
    sample("above",m,{});
    sample("factor",Material{{0.21404114f,0.003130805f,0.0015479876f,0.75f},0.85f,0.26f},{});
    auto texture=t;
    texture.normal[1]=0;
    texture.normal[2]=1;
    sample("mapped",Material{},texture);
    auto wrong=t;
    std::swap(wrong.metallicRoughness[1],wrong.metallicRoughness[2]);
    sample("swapped",a,wrong);
    for (float bad : {-0.01f,1.01f,NAN,INFINITY,-INFINITY})
    {
        auto b=a;
        b.metallic=bad;
        invalid(b,t);
        b=a;
        b.roughness=bad;
        invalid(b,t);
        for (unsigned k=0;k<4;++k)
        {
            b=a;
            b.baseColor[k]=bad;
            invalid(b,t);
            auto q=t;
            q.baseColorSrgb[k]=bad;
            invalid(a,q);
            q=t;
            q.metallicRoughness[k]=bad;
            invalid(a,q);
        }
    }
    invalid(a,{{},{},{0,0,0}});
    invalid(a,{{},{},{NAN,0,1}});
    invalid(a,{{},{},{0,0,INFINITY}});
    invalid(a,{{},{},{0,0,1e-15f}});
    // A large valid vector should not overflow the normalization.
    MaterialTexels big{};
    big.normal[1] = 3e37f;
    big.normal[2] = 4e37f;
    sample("large",a,big);
    sample("boundary",{},{{10.0f/255,11.0f/255,128.0f/255,64.0f/255},{1,10.0f/255,11.0f/255,0}});    std::fprintf(stderr,"74 invalid channel and normal inputs rejected\n");
}
