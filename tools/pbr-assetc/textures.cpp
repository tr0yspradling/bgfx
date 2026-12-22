#include "textures.h"
#include <cmath>

namespace pbr_assetc
{
    namespace
    {
        using Views = std::array<size_t, 3>;

        // The source front end validates sampler enums, material factors and UV
        // references. Retain sampler state per binding, mip storage per image/role.
        bool bind(const cgltf_data& source, const cgltf_texture_view& ref, Role role,
                  std::vector<Views>& slots, TextureSet& set, Binding& dst)
        {
            if (!ref.texture)
                return true;
            const auto* image = ref.texture->image;
            const auto* sampler = ref.texture->sampler;
            if (!image || !sampler || (ref.texcoord != 0 && ref.texcoord != 1))
                return false;
            const size_t index = image - source.images;
            auto& slot = slots[index][size_t(role)];
            if (slot == noView)
            {
                slot = set.views.size();
                set.views.push_back({index, role, {}});
            }
            dst.view = slot;
            dst.uv = ref.texcoord;
            dst.s = sampler->wrap_s;
            dst.t = sampler->wrap_t;
            if (sampler->mag_filter != cgltf_filter_type_undefined)
                dst.mag = sampler->mag_filter;
            if (sampler->min_filter != cgltf_filter_type_undefined)
                dst.min = sampler->min_filter;
            return true;
        }

        bool evaluate(const TextureSet& set, const Instance& item, const Primitive& p,
                      double lod, Probe& out, Diagnostic& error)
        {
            const auto& m = set.materials[p.material];
            const auto v = out.vertex;
            const auto* color = p.find("COLOR_0");
            const auto tint = color ? color->values[v] : Element{1, 1, 1, 1};
            const Attribute* uv[] = {p.find("TEXCOORD_0"), p.find("TEXCOORD_1")};
            for (const auto* binding : {&m.base, &m.surface, &m.occlusion, &m.normal, &m.emission})
                if (binding->view != noView && !uv[binding->uv])
                    return error.fail("missing-uv", "/meshes/" + std::to_string(item.mesh),
                                      "Missing texture coordinates");
            auto read = [&](const Binding& b) -> std::array<double, 4>
            {
                if (b.view == noView)
                    return {1, 1, 1, 1};
                return sample(set.views[b.view], b, uv[b.uv]->values[v], lod);
            };

            out.base = read(m.base);
            for (size_t k = 0; k < 4; ++k)
                out.base[k] *= double(m.color[k])*tint[k];
            // Compare at the same precision as the material cutoff. Retain equality
            // without introducing a tolerance that would keep the preceding float.
            out.base[3] = float(out.base[3]);
            out.colorCovered = m.covered(out.base[3]);
            // The depth-only path needs just the base alpha, factor and vertex alpha.
            out.shadowCovered = !m.masked || m.covered(float(read(m.base)[3] * (double(m.color[3])*tint[3])));
            out.doubleSided = p.doubleSided;
            const auto surface = read(m.surface);
            out.roughness = surface[1]*m.roughness;
            out.metallic = surface[2]*m.metallic;
            out.occlusion = 1 + m.strength*(read(m.occlusion)[0]-1);
            const auto emission = read(m.emission);
            for (size_t k = 0; k < 3; ++k)
                out.emissive[k] = emission[k]*m.emissive[k];

            const auto& normal = p.find("NORMAL")->values[v];
            out.direction = {0, 0, 1};
            if (m.normal.view == noView)
            {
                out.front = worldNormal(item.world, normal);
                for (size_t k = 0; k < 3; ++k)
                    out.back[k] = -out.front[k];
                return true;
            }
            const auto signedTexel = read(m.normal);
            Vec3 direction{m.scale*signedTexel[0], m.scale*signedTexel[1], signedTexel[2]};
            const double magnitude = length(direction);
            if (magnitude > 0 && std::isfinite(magnitude))
                for (size_t k = 0; k < 3; ++k)
                    out.direction[k] = direction[k]/magnitude;
            else
                out.fallback = true;
            Frame frame;
            const auto* tangent = p.find("TANGENT");
            if (!tangent || !worldFrame(item, normal, tangent->values[v], frame))
                return error.fail("world-tangent", "/nodes/" + std::to_string(item.node),
                                  "Cannot project normal map tangent frame");
            out.front = frame.map(out.direction, false);
            out.back = frame.map(out.direction, true);
            return true;
        }
    }

    bool prepareTextures(const cgltf_data& source, TextureSet& out, Diagnostic& error)
    {
        if (source.images_count > maxEntries || source.textures_count > maxEntries
            || source.samplers_count > maxEntries || source.materials_count > maxEntries)
            return error.fail("limit", "document", "Too many material or texture objects");
        TextureSet set;
        std::vector<Views> slots(source.images_count, Views{noView, noView, noView});
        set.materials.resize(source.materials_count);
        for (size_t i = 0; i < source.materials_count; ++i)
        {
            const auto& src = source.materials[i];
            const auto& pbr = src.pbr_metallic_roughness;
            auto& m = set.materials[i];
            std::copy_n(pbr.base_color_factor, 4, m.color.begin());
            std::copy_n(src.emissive_factor, 3, m.emissive.begin());
            m.metallic = pbr.metallic_factor;
            m.roughness = pbr.roughness_factor;
            m.scale = src.normal_texture.scale;
            m.strength = src.occlusion_texture.scale;
            m.masked = src.alpha_mode == cgltf_alpha_mode_mask;
            m.cutoff = src.alpha_cutoff;
            if (!bind(source, pbr.base_color_texture, Role::Color, slots, set, m.base)
                || !bind(source, pbr.metallic_roughness_texture, Role::Data, slots, set, m.surface)
                || !bind(source, src.occlusion_texture, Role::Data, slots, set, m.occlusion)
                || !bind(source, src.emissive_texture, Role::Color, slots, set, m.emission)
                || !bind(source, src.normal_texture, Role::Normal, slots, set, m.normal)
                || !std::isfinite(m.cutoff) || !std::isfinite(m.scale))
                return error.fail("material-value", "/materials/" + std::to_string(i),
                                  "Invalid material binding or factor");
        }

        size_t remaining = maxPixels;
        for (size_t i = 0; i < slots.size(); ++i)
        {
            EncodedImage pixels;
            if (!decodeImage(source, i, remaining, pixels, error))
                return false;
            // Decode every source once, including unreferenced images.
            for (const auto id : slots[i])
                if (id != noView)
                    generateMips(set.views[id], pixels);
        }
        set.decodedPixels = maxPixels - remaining;
        out = std::move(set);
        return true;
    }

    bool inspectTextures(const TextureSet& textures, const Scene& scene, Inspection& out, Diagnostic& error)
    {
        for (const auto& item : scene.instances)
        {
            const auto& primitives = scene.meshes[item.mesh].primitives;
            for (size_t i = 0; i < primitives.size(); ++i)
            {
                const auto& p = primitives[i];
                if (p.material >= textures.materials.size())
                    return error.fail("reference", "/meshes/" + std::to_string(item.mesh),
                                      "Missing resolved material");
                const auto count = p.attributes.front().values.size();
                for (size_t j = 0; j < count; ++j)
                {
                    if (out.probes.size() == maxProbes)
                    {
                        out.truncated = true;
                        return true;
                    }
                    Probe probe{};
                    probe.node = item.node;
                    probe.mesh = item.mesh;
                    probe.primitive = i;
                    probe.vertex = j;
                    probe.material = p.material;
                    if (!evaluate(textures, item, p, out.lod, probe, error))
                        return false;
                    out.fallbacks += probe.fallback;
                    out.probes.push_back(probe);
                }
            }
        }
        return true;
    }
}
