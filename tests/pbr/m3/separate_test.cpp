// Host-only tests. No dependency on image decoders or runtime rendering.
#include "separate.h"
#include <cstdio>
#include <limits>

using namespace pbr_bake;

#define CHECK(test) do { if (!(test)) { std::fprintf(stderr,"line %d: %s\n",__LINE__,#test); return 1; } } while (false)

int main()
{
    constexpr double pi=std::numbers::pi;
    constexpr double inf=std::numeric_limits<double>::infinity();
    constexpr double nan=std::numeric_limits<double>::quiet_NaN();
    constexpr double eps=std::numeric_limits<float>::epsilon();
    static_assert(sizeof(Pixel)==3*sizeof(float));
    constexpr unsigned h=128,w=2*h;
    Panorama source{w,h,std::vector<Pixel>(w*h,{300,150,80})};
    Panorama result;
    std::string reason="stale";
    CompactLight seam{{0,0,-7},{250,130,52},24000};
    CHECK(separate(source,seam,result,reason) && reason.empty());
    CHECK(result.width==w && result.height==h && result.pixels.size()==w*h);
    // Angular distance from -Z is symmetric about both the equator and seam.
    // Use the product of latitude and wrapped longitude cosines as an oracle.
    for (unsigned y=0;y<h;++y)
        for (unsigned x=0;x<w;++x)
        {
            const double a=(std::min(x,w-1-x)+.5)*pi/h;
            const double b=(std::abs(y+.5-h/2))*pi/h;
            const double t=std::exp(24000*(std::cos(a)*std::cos(b)-1));
            const Pixel p=result.pixels[y*w+x];
            CHECK(physical(rgb(p)) && p.r==float(300-250*t) && p.g==float(150-130*t) && p.b==float(80-52*t));
            CHECK(source.pixels[y*w+x].r==300);
        }

    // A center in the northwest quadrant, above the equator.
    constexpr unsigned i=40,j=20;
    const double az=(i+.5)*pi/h,el=(j+.5)*pi/h;
    const Vec3 ray={-std::sin(az)*std::sin(el),std::cos(el),-std::cos(az)*std::sin(el)};
    CHECK(separate(source,{ray,{1,0,2},4096},result,reason));
    Pixel marked=result.pixels[j*w+i];
    CHECK(marked.r==299 && marked.g==150 && marked.b==78);

    // Two pixel centers at -X and +X. Allow one epsilon of FP32 rounding,
    // preserve exact residuals, and handle replacement with an aliased input.
    Panorama pair{2,1,{{0,0,0},{1,65504,3}}};
    const CompactLight exact{{2,0,0},{1+eps,65504,1},65536};
    CHECK(separate(pair,exact,result,reason));
    CHECK(result.pixels[1].r==0 && result.pixels[1].g==0 && result.pixels[1].b==2);
    CHECK(separate(pair,exact,pair,reason) && pair.pixels[1].b==2);

    unsigned count=0;
    auto rejected=[&](const Panorama& input, CompactLight l) {
        reason.clear();
        const Pixel* prior=result.pixels.data();
        if (separate(input,l,result,reason) || reason.empty() || result.width!=2 || result.height!=1
            || result.pixels.size()!=2 || result.pixels.data()!=prior)
            return false;
        ++count;
        Pixel a=prior[0],b=prior[1];
        return a.r==0 && a.g==0 && a.b==0 && b.r==0 && b.g==0 && b.b==2;
    };
    const CompactLight valid{{1,0,0},{0,0,2},4096};
    CHECK(rejected({},valid));
    CHECK(rejected({3,1,{{},{},{}}},valid));
    CHECK(rejected({4098,2049,{}},valid));
    CHECK(rejected({2,1,{{}}},valid));
    CHECK(rejected({2,1,{{},{},{}}},valid));
    for (double k:{4095.,65537.,nan,inf})
        CHECK(rejected(pair,{valid.axis,valid.peak,k}));
    for (Vec3 v: {Vec3{},Vec3{0,nan,1},Vec3{inf,1,1}})
        CHECK(rejected(pair,{v,valid.peak,4096}));
    for (Vec3 v: {Vec3{},Vec3{0,0,-1},Vec3{0,0,65505},Vec3{nan,0,1},Vec3{0,inf,1}})
        CHECK(rejected(source,{valid.axis,v,4096}));
    // Isolate the peak cap from the separate overdraw check.
    CHECK(rejected({2,1,{{},{0,0,70000}}},{valid.axis,{0,0,65505},4096}));
    CHECK(rejected(pair,{valid.axis,{0,0,2+6*eps},4096}));
    CHECK(rejected(pair,{valid.axis,{1e-12,0,0},4096}));
    CHECK(rejected(pair,{{-1,0,0},valid.peak,4096}));
    for (double value:{-1.,nan,inf})
    {
        pair.pixels[1].r=float(value);
        CHECK(rejected(pair,valid));
    }
    std::printf("centered seam, offset, rounding, alias and %u rejections passed\n",count);
}
