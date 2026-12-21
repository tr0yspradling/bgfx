// ENV-03. Compare emitted bytes with M2-T04 separately.
#include "../../../tools/pbr-bake/reflectance.h"
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <limits>

using namespace pbr_bake;

int main(int argc, char** argv)
{
    static_assert(reflectanceRevision == 2 && reflectanceSamples == 32768 && size == 256);
    if (argc != 2)
        return 2;

    std::string reason;
    std::vector<float> first{42}, second;
    for (unsigned workers : {0u, 257u})
    {
        reason.clear();
        if (bakeReflectance(workers, first, reason) || reason.empty()
        || first.size() != 1 || first[0] != 42)
            return 3;
    }

    // The final case has a positive deficit only before conversion to float.
    if (detail::validReflectance({std::numeric_limits<double>::infinity(), 0, .3, .2})
    || detail::validReflectance({.2, -.1, .3, .2})
    || detail::validReflectance({.9, .2, .3, .2})
    || detail::validReflectance({.2, .1, .3, .7-1e-10}))
        return 4;

    if (!bakeReflectance(4, first, reason) || !reason.empty()
    || !bakeReflectance(8, second, reason) || !reason.empty())
    {
        std::fprintf(stderr, "bake failed: %s\n", reason.c_str());
        return 5;
    }
    const auto bytes = first.size()*sizeof(float);
    if (first.size() != 4*size*size || first.size() != second.size()
    || std::memcmp(first.data(), second.data(), bytes) != 0)
        return 6;

    float minDeficit = 1;
    double maxGrazingError = 0;
    const auto points = sequence(reflectanceSamples);
    for (unsigned y = 0; y < size; ++y)
    {
        const float* row = first.data()+4*y*size;
        const double r = roughness(y);
        const Cell probe = integrate(1e-12, r*r, points);
        const double error = std::abs(probe.a-row[0])+std::abs(probe.b-row[1]);
        if (!(error < 1e-6))
            return 7;
        maxGrazingError = std::max(maxGrazingError, error);
        for (unsigned x = 0; x < size; ++x)
        {
            const float* p = row+4*x;
            const float mean = p[2]+p[3];
            if (!(p[0] >= 0 && p[1] >= 0 && p[0]+p[1] <= 1
            && p[2] == row[2] && p[3] == row[3] && p[2] >= 0 && p[3] >= 0
            && mean > 0 && mean < 1))
                return 8;
            minDeficit = std::min(minDeficit, 1-mean);
        }
    }
    const float* end = first.data()+first.size()-4;
    const double roughNormal = double(end[0])+end[1];
    if (std::abs(roughNormal-(1-std::numbers::ln2)) > .0005)
        return 9;

    std::FILE* out = std::fopen(argv[1], "wbx");
    if (!out)
    {
        std::perror(argv[1]);
        return 10;
    }
    const bool written = std::fwrite(first.data(), 1, bytes, out) == bytes;
    if (std::fclose(out) || !written)
    {
        std::remove(argv[1]);
        return 11;
    }
    std::printf("revision=%u samples=%u workers=4,8 identical bytes=%zu "
                "min_deficit=%.9g max_grazing_error=%.9g rough_normal=%.12g\n",
                reflectanceRevision, reflectanceSamples, bytes, minDeficit, maxGrazingError, roughNormal);
    return 0;
}
