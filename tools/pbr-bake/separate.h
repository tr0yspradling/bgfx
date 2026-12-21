#pragma once
#include "cube.h"

namespace pbr_bake
{
    // Peak RGB uses the same linear units and scale as the full panorama.
    struct CompactLight { Vec3 axis,peak; double sharpness; };

    // Subtract a declared spherical exponential for separate evaluation.
    // Keep the full source for diffuse integration and the visible background.
    bool separate(const Panorama& full,const CompactLight& light,Panorama& residual,std::string& reason);
}
