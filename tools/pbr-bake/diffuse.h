#pragma once
#include "cube.h"

namespace pbr_bake
{
    // Irradiance divided by pi on 32x32 faces. Every base texel
    // contributes its own solid angle and projected cosine.
    bool bakeDiffuse(const Cube& source,unsigned workers,CubeLevel& result,std::string& reason);
}
