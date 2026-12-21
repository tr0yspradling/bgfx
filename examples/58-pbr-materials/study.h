// Keyboard state shared by the window, the still review and the two turns.
#pragma once

#include <bgfx/pbr.h>
#include <algorithm>
#include <cmath>
#include <numbers>

namespace study
{
    using Mode = bgfx::pbr::LightingMode;
    constexpr Mode views[] = {Mode::Irradiance,Mode::Combined,Mode::Direct,Mode::DiffuseTotal,
        Mode::SpecularTotal,Mode::Environment,Mode::Normal,Mode::BaseColor,Mode::Inputs,Mode::Prefiltered,
        Mode::Diagnostics};

    struct State
    {
        bool orbit=true, labels=true, spheres=false, outdoor=false;
        double angle=0;
        int choice=1, quarters=4;

        Mode mode() const { return views[choice]; }
        float intensity() const { return quarters*.25f; }

        void turn(double degrees)
        {
            angle=std::fmod(angle+degrees,360.);
            if (angle<0) angle+=360.;
            orbit=false;
        }

        void key(unsigned ch)
        {
            if (ch>='0' && ch<='9')
                choice=int(ch-'0');
            else switch (ch)
            {
            case 'f': choice=10; break;
            case ' ': orbit=!orbit; break;
            case 'g': spheres=!spheres; break;
            case 'h': labels=!labels; break;
            case 's': case '\t': outdoor=!outdoor; break;
            case '[': turn(-1); break;
            case ']': turn(1); break;
            case '-': quarters=std::max(0,quarters-1); break;
            case '=': case '+': quarters=std::min(16,quarters+1); break;
            case 'r': *this=State{}; break;
            }
        }

        void tick(double dt)
        {
            if (orbit && dt>0 && std::isfinite(dt))
                angle=std::fmod(angle+std::fmod(dt,24.)*15,360.);
        }

        bgfx::pbr::Lighting light() const
        {
            bgfx::pbr::Lighting value;
            value.orthographic=true;
            value.scattering=bgfx::pbr::Scattering::Compensated;
            value.mode=mode();
            value.toLight[0]=-.47f;
            value.toLight[1]=.67f;
            value.toLight[2]=.575f;
            for (float& lux : value.illuminance)
                lux=2.15f;
            const double half=angle*std::numbers::pi/360.;
            value.environment.rotation[1]=float(std::sin(half));
            value.environment.rotation[3]=float(std::cos(half));
            value.environment.intensity=intensity();
            return value;
        }
    };
}
