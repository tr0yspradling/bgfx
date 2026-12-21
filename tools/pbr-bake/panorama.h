#pragma once

#include <cstdint>
#include <string>
#include <vector>

namespace pbr_bake
{
struct Pixel { float r,g,b; };
struct Panorama
{
    uint32_t width=0,height=0;
    std::vector<Pixel> pixels;
};

// Explicit "linear-srgb" (BT.709, D65), 2:1, top down, at most 4096 x 2048.
// EXR v2 requires ascending, uncompressed FLOAT scanlines (RGB or opaque
// RGBA), matching zero-origin windows and default aspect and screen fields.
// Optional attributes are BT.709 chromaticities and the fixture scanline hash.
// RGBE requires the bare Radiance or RGBE signature, FORMAT=32-bit_rle_rgbe,
// then a blank line and -Y +X dimensions. Use flat rows below width 8 and
// standard per-channel RLE otherwise. bimg uses midpoint RGBE reconstruction.
// Caller identifies and verifies the source file and its license and hashes.
// Positive scale applies once. Failure preserves out and sets error.
bool loadPanorama(const char* path, const char* colorSpace, double scale,
                  Panorama& out, std::string& error);
}
