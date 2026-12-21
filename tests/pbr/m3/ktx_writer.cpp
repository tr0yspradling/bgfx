// Binary stdout is compared with independently packed fixtures.
#include "ktx.h"
#include <cstdio>
#include <limits>

using namespace pbr_bake;

static CubeLevel level(unsigned size)
{
    CubeLevel result{size,{}};
    for (unsigned i=0;i<6*size*size;++i)
        result.pixels.push_back({float(i),float(size),float(i)/32});
    return result;
}

int main()
{
    std::vector<uint8_t> out{7,8};
    const auto sentinel=out;
    std::string why;
    auto rejected=[&](const std::vector<CubeLevel>& levels)
    {
        why.clear();
        return !encodeCube(levels,out,why) && !why.empty() && out==sentinel;
    };
    if (!rejected({}) || !rejected({{0,{}}}) || !rejected({{4096,{}}})
        || !rejected({level(3)}) || !rejected({level(4),level(1)})
        || !rejected({level(1),level(1)}) || !rejected({level(2),level(2)}))
        return 1;
    auto broken=level(1);
    broken.pixels.pop_back();
    if (!rejected({level(2),broken})) return 2;
    broken.pixels.resize(7);
    if (!rejected({broken})) return 3;
    for (float v : {-1.f, NAN, INFINITY, 65504.01f, 0x1p-25f, 0x1p-30f})
    {
        auto invalid=level(1);
        invalid.pixels.back().b=v;
        if (!rejected({level(2),invalid})) return 4;
    }

    auto badTable=[&](unsigned w,unsigned h,unsigned channels,const std::vector<float>& src)
    {
        why.clear();
        return !encodeTable(w,h,channels,src,out,why) && !why.empty() && out==sentinel;
    };
    if (!badTable(0,2,1,{}) || !badTable(2,0,4,{}) || !badTable(2049,1,1,std::vector<float>(2049))
        || !badTable(1,2049,1,std::vector<float>(2049)) || !badTable(1,1,2,{1,2})
        || !badTable(2,1,1,{1}) || !badTable(1,1,1,{1,2}))
        return 5;
    for (float v : {-1.f, NAN, INFINITY})
        if (!badTable(1,1,4,{1,2,3,v})) return 6;

    auto emit=[&] { return why.empty() && std::fwrite(out.data(),1,out.size(),stdout)==out.size(); };
    std::vector<CubeLevel> cube{level(4),level(2),level(1)};
    cube[0].pixels[0]={1+0x1p-11f,1+3*0x1p-11f,65504};
    cube[0].pixels[1]={0x1.000002p-25f,0x1.ffcp-15f,0x1.ffep+1f};
    for (unsigned count : {1,2,3})
        if (!encodeCube(std::span(cube).first(count),out,why) || !emit()) return 7;
    // All positive adjacent finite half pairs. Exercise both sides of every
    // rounding boundary using the neighboring binary32 values.
    auto exact=[](unsigned code)
    {
        if (code<1024) return std::ldexp(float(code),-24);
        return std::ldexp(float(1024+(code%1024)),int(code/1024)-25);
    };
    CubeLevel boundaries{128,std::vector<Pixel>(6*128*128)};
    for (unsigned code=1;code<0x7bff;++code)
    {
        float midpoint=(exact(code)+exact(code+1))*.5f;
        boundaries.pixels[code]={std::nextafter(midpoint,0.f),midpoint,std::nextafter(midpoint,INFINITY)};
    }
    if (!encodeCube({&boundaries,1},out,why) || !emit()) return 9;
    for (unsigned channels : {1,4})
    {
        std::vector<float> src(6*channels);
        for (unsigned i=0;i<src.size();++i) src[i]=float(i)*0.125f;
        src[0]=-0.f;
        src[1]=std::numeric_limits<float>::denorm_min();
        src[2]=std::numeric_limits<float>::max();
        if (!encodeTable(3,2,channels,src,out,why) || !emit()) return 8;
    }
}
