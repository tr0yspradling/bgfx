// Example 58. All coordinates are points on the same 1920 x 1280 layout
// used by the orthographic camera and the source panorama.
#pragma once
#include "study.h"
#include "type_macos.h"

namespace study
{
    inline unsigned heading(const State& s)
    {
        return unsigned(std::round(s.angle))%360;
    }

    inline void annotate(TypeLayer& plate, const State& s)
    {
        constexpr uint32_t paper=0xf3f4f2, muted=0xa4aeb9, rule=0x3a434d;
        const uint32_t ink=s.outdoor ? 0x86d8e7 : 0xffba80;
        NSString* names[]={@"Irradiance", @"Combined", @"Direct", @"Diffuse", @"Specular",
            @"Environment", @"Normals", @"Base color", @"Material inputs", @"Prefilter", @"Face diagnostics"};
        for (int i=0;i<12;++i)
        {
            const float a=float(i)*std::numbers::pi_v<float>/6;
            const float dx=std::cos(a), dy=std::sin(a);
            plate.line(92+21*dx,73+21*dy,92+29*dx,73+29*dy,3,ink);
        }
        plate.disk(92,73,15,ink);
        plate.text(s.outdoor ? @"Outdoor light" : @"Studio light",147,48,42,paper,.42);
        plate.text(@"VIEW",473,41,17,muted,.32);
        plate.text(names[s.choice],472,66,29,ink,.35);
        // Fiducials for -X, +Z and +X.
        for (int i=-1;i<=1;++i)
        {
            const int x=1005+i*125;
            plate.box(x-1,105,2,14,paper,.95);
            plate.box(x-1,29,2,14,paper,.95);
        }
        plate.text(@"ROTATION",1344,41,17,muted,.32);
        plate.text([NSString stringWithFormat:@"%03u°",heading(s)],1343,65,31,paper,.32,0,true);
        plate.text(@"INTENSITY",1524,41,17,muted,.32);
        plate.text([NSString stringWithFormat:@"%.2f×",s.intensity()],1523,65,31,paper,.32,0,true);
        plate.disk(1737,74,6,s.orbit ? ink : muted);
        plate.text(s.orbit ? @"Playing" : @"Paused",1756,59,24,s.orbit ? ink : muted,.2);
        plate.box(64,145,1792,1,rule);

        NSString* titles[]={@"Matte paint",@"Polished metal",@"Rough ceramic"};
        NSString* inputs[]={@"0.48 roughness  ·  0 metallic",@"0.08 roughness  ·  1 metallic",
                            @"0.85 roughness  ·  0 metallic"};
        for (int i=0;i<3;++i)
        {
            const int x=350+610*i;
            plate.text(titles[i],x,688,34,paper,.38,1);
            plate.text(inputs[i],x,739,22,muted,0,1,true);
        }
        plate.box(64,811,1792,1,rule);
        plate.text(@"Chrome",180,1101,27,paper,.34,1);
        plate.text(@"Matte",485,1101,27,paper,.34,1);
        plate.text(@"ROUGHNESS",1270,843,18,muted,.28,1);
        NSString* ticks[]={@"0.00",@"0.25",@"0.50",@"0.75",@"1.00"};
        for (int i=0;i<5;++i)
        {
            const int x=720+275*i;
            plate.box(x-1,1078,2,10,muted,.75);
            plate.text(ticks[i],x,1103,22,paper,.16,1,true);
        }
        plate.box(64,1181,1792,1,rule);
        const auto hint=[&](int x,NSString* key,int advance,NSString* action) {
            plate.text(key,x,1215,22,ink,.46);
            plate.text(action,x+advance,1215,22,muted,.1);
        };
        hint(64,@"0–9  F",77,@"Views");
        hint(282,@"Tab",53,@"Sky");
        hint(464,@"Space",78,s.orbit ? @"Pause" : @"Play");
        hint(701,@"←  →",74,@"Rotate");
        hint(937,@"−  +",62,@"Intensity");
        hint(1202,@"G",31,s.spheres ? @"Sculptures" : @"Spheres");
        hint(1456,@"H",31,@"Labels");
        hint(1680,@"R",31,@"Reset");
    }
}
