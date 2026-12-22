// Offline material preparation. All retained data is independent of cgltf storage.
#pragma once

#include "image.h"

namespace pbr_assetc
{
    constexpr size_t maxPixels = 1 << 24;
    constexpr size_t maxProbes = 256;
    constexpr size_t noView = size_t(-1);
    enum class Role { Color, Data, Normal };

    struct Pyramid
    {
        size_t image;
        Role role;
        std::vector<Image> levels;
    };

    struct Binding
    {
        size_t view = noView;
        int uv = 0;
        cgltf_wrap_mode s = cgltf_wrap_mode_repeat, t = cgltf_wrap_mode_repeat;
        cgltf_filter_type mag = cgltf_filter_type_linear, min = cgltf_filter_type_linear_mipmap_linear;
    };

    struct Material
    {
        Binding base, surface, occlusion, normal, emission;
        Element color;
        Vec3 emissive;
        double metallic, roughness, strength, scale;
        float cutoff;
        bool masked;

        bool covered(float alpha) const { return !masked || alpha >= cutoff; }
    };

    struct TextureSet
    {
        std::vector<Pyramid> views;
        std::vector<Material> materials;
        size_t decodedPixels = 0;
    };

    struct Probe
    {
        size_t node, mesh, primitive, vertex, material;
        std::array<double, 4> base;
        double metallic, roughness, occlusion;
        Vec3 emissive, direction, front, back;
        bool fallback, doubleSided, colorCovered, shadowCovered;
    };

    struct Inspection
    {
        double lod = 0;
        std::vector<Probe> probes;
        size_t fallbacks = 0;
        bool truncated = false;
    };

    void generateMips(Pyramid& view, const EncodedImage& src);
    std::array<double, 4> sample(const Pyramid& view, const Binding& binding, const Element& uv, double lod);
    bool prepareTextures(const cgltf_data& source, TextureSet& out, Diagnostic& error);
    bool inspectTextures(const TextureSet& textures, const Scene& scene, Inspection& out, Diagnostic& error);
}
