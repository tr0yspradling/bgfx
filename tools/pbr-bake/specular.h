#pragma once
#include "cube.h"

namespace pbr_bake
{
    inline double filterRoughness(unsigned level) { return .06+.94*level/6; }

    enum class Sampling { Uniform, EqualWork };
    // Spend the saved output texels on denser quadrature of broader lobes.
    // Uniform retains the initial controls for direct comparisons.
    inline unsigned filterSamples(unsigned base,unsigned level,Sampling mode)
    {
        return mode==Sampling::Uniform ? base : std::min(131072u,base<<(2*level));
    }

    // Normalized reflected radiance only. No material tint, visibility,
    // multi-bounce compensation or transfer function belongs in these levels.
    bool bakeSpecular(const Cube& source,unsigned samples,unsigned workers,Cube& out,std::string& reason,
                      Sampling mode=Sampling::EqualWork);
}
