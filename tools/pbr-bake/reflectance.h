#pragma once

#include "basis.h"
#include <memory>
#include <string>

namespace pbr_bake
{
    // Revision 2 fixes the M2-T04 sequence, sqrt(view cosine) grid and RGBA32F storage.
    inline constexpr unsigned reflectanceRevision = 2;
    inline constexpr unsigned reflectanceSamples = 32768;

    namespace detail
    {
        inline bool validReflectance(const Cell& c)
        {
            // Permit double accumulation roundoff at the unit grazing limit.
            // Check the sums again with the precision used by both lighting paths.
            const double mean = c.meanA+c.meanB;
            if (!(c.a >= 0 && c.b >= 0 && c.a+c.b <= 1+1e-12
               && c.meanA >= 0 && c.meanB >= 0 && mean > 0 && mean < 1))
                return false;

            const float packedMean = float(c.meanA)+float(c.meanB);
            return float(c.a)+float(c.b) <= 1 && packedMean > 0 && packedMean < 1;
        }
    }

    inline bool bakeReflectance(unsigned workers, std::vector<float>& out, std::string& reason)
    {
        static_assert(size == 256 && sizeof(float) == 4);
        auto basis = std::make_unique<Basis>();
        if (!generate(*basis, reflectanceSamples, Layout::Sqrt, workers))
        {
            reason = "reflectance requires 1 to 256 workers";
            return false;
        }

        std::vector<float> packed;
        packed.reserve(4*size*size);
        for (const Row& row : *basis)
        {
            for (const Cell& c : row)
            {
                if (!detail::validReflectance(c))
                {
                    reason = "invalid reflectance or lost mean deficit";
                    return false;
                }
                packed.insert(packed.end(), {float(c.a), float(c.b), float(c.meanA), float(c.meanB)});
            }
        }
        out.swap(packed);
        reason.clear();
        return true;
    }
}
