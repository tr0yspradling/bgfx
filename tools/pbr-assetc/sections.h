#pragma once

#include "textures.h"

namespace pbr_assetc
{
    // Private stream for asset_pack.py. No hashes or source paths in this stage.
    bool writeSections(const Scene& scene, const TextureSet& set, Diagnostic& error);
}
