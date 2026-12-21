#pragma once
#include <string>
#include <vector>

namespace pbr_bake
{
    // Scalar response of a unit spherical exponential to the normalized
    // GGX prefilter. Both axes include their endpoints. Row-major R32F.
    // x=sqrt(length(R-axis)/2), y=log(r/.06)/log(1/.06).
    constexpr unsigned kCompactWidth=512,kCompactHeight=128;
    bool bakeCompact(double sharpness,std::vector<float>& out,std::string& reason);
}
