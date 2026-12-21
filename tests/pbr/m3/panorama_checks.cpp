#include "panorama.h"
#include <cmath>
#include <cstdio>
#include <limits>

using namespace pbr_bake;

int main(int argc, char** argv)
{
    if (argc<12)
        return 2;
    Panorama p;
    std::string error;
    auto valid=[&](const char* path, unsigned w, unsigned h, Pixel first, Pixel last)
    {
        auto equal=[](Pixel a,Pixel b){ return a.r==b.r && a.g==b.g && a.b==b.b; };
        error="stale";
        return loadPanorama(path,"linear-srgb",2,p,error) && error.empty()
            && p.width==w && p.height==h && p.pixels.size()==w*h
            && equal(p.pixels.front(),first) && equal(p.pixels.back(),last);
    };
    for (int i=1;i<=7;++i)
    {
        if (!loadPanorama(argv[i],"linear-srgb",1,p,error) || p.width!=2048 || p.height!=1024
            || p.pixels.size()!=2048*1024)
        {
            std::fprintf(stderr,"%s: %s\n",argv[i],error.c_str());
            return 3;
        }
    }
    if (!valid(argv[8],4,2,{4,2,.5f},{8,6,10})
        || !valid(argv[9],8,4,{257,129,65},{257,129,65})
        || !valid(argv[10],4,2,{257,129,65},{257,129,65})
        || !valid(argv[11],4,2,{4,2,.5f},{8,6,10}))
    {
        std::fprintf(stderr,"valid fixture: %s\n",error.c_str());
        return 4;
    }
    const auto* previous=p.pixels.data();
    const auto pixels=p.pixels;
    auto reject=[&](const char* path,const char* color,double scale)
    {
        error.clear();
        if (loadPanorama(path,color,scale,p,error) || error.empty()
            || p.width!=4 || p.height!=2 || p.pixels.size()!=8 || previous!=p.pixels.data())
            return false;
        for (unsigned i=0;i<8;++i)
        {
            Pixel a=p.pixels[i],b=pixels[i];
            if (a.r!=b.r || a.g!=b.g || a.b!=b.b)
                return false;
        }
        std::puts(error.c_str());
        return true;
    };
    const char* space="linear-srgb";
    if (!reject(nullptr,space,1) || !reject(argv[11],nullptr,1)
        || !reject(argv[11],"srgb",1) || !reject(argv[11],"linear-bt2020",1))
        return 5;
    for (double s : {0.,-1.,std::nan(""),std::numeric_limits<double>::infinity(),1e40,1e-80})
        if (!reject(argv[11],space,s))
            return 6;
    for (int i=12;i<argc;++i)
        if (!reject(argv[i],space,1))
        {
            std::fprintf(stderr,"failed rejection: %s\n",argv[i]);
            return 7;
        }
    return 0;
}
