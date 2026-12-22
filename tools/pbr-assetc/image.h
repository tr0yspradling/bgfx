// Offline source pixels retain encoded RGB and straight alpha until a material selects a role.
#pragma once

#include "mesh.h"

namespace pbr_assetc
{
    template<class Pixel>
    struct Raster
    {
        uint32_t width = 0, height = 0;
        std::vector<Pixel> pixels;
    };

    using EncodedImage = Raster<std::array<uint16_t, 4>>;
    using Image = Raster<Element>;

    bool decodeImage(const cgltf_data& source, size_t index, size_t& remainingPixels, EncodedImage& out, Diagnostic& error);
}
