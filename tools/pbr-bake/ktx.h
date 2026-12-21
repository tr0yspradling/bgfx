#pragma once
#include "cube.h"
#include <span>

namespace pbr_bake
{
    // Linear KTX1, nonnegative finite channels, maximum dimension 2048.
    // Failure preserves out and sets reason. Cube levels follow faceRay order,
    // starting at a power of two and optionally halving down to one texel.
    // RGB must fit binary16 without clipping or rounding positive light to zero.
    bool encodeCube(std::span<const CubeLevel> levels,std::vector<uint8_t>& out,std::string& reason);

    // One 2D level, interleaved R32F or RGBA32F in row order.
    bool encodeTable(unsigned width,unsigned height,unsigned channels,std::span<const float> values,
                     std::vector<uint8_t>& out,std::string& reason);
}
