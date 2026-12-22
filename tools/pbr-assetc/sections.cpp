#include "sections.h"
#include <bit>
#include <cstdio>

namespace pbr_assetc
{
    namespace
    {
        static_assert(std::endian::native == std::endian::little);
        static_assert(sizeof(float) == 4 && std::numeric_limits<float>::is_iec559);
        static_assert(sizeof(Element) == 16);

        struct Words : std::vector<uint32_t>
        {
            void numbers(std::initializer_list<size_t> values)
            {
                for (auto v : values)
                    push_back(uint32_t(v));
            }

            void scalar(double value) { push_back(std::bit_cast<uint32_t>(float(value))); }

            template<class T>
            void floats(const T& values, size_t width)
            {
                for (size_t i = 0; i < width; ++i)
                    scalar(values[i]);
            }

            bool write() const
            {
                return empty() || std::fwrite(data(), 4, size(), stdout) == size();
            }
        };

        struct Geometry
        {
            Words vertices, indices, primitives, instances;

            bool append(const Primitive& p, size_t mesh, size_t ordinal, const TextureSet& set)
            {
                if (p.material >= set.materials.size())
                    return false;
                const auto& m = set.materials[p.material];
                const auto& positions = p.find("POSITION")->values;
                const auto& normals = p.find("NORMAL")->values;
                const auto* tangent = p.find("TANGENT");
                const auto* uv0 = p.find("TEXCOORD_0");
                const auto* uv1 = p.find("TEXCOORD_1");
                const auto* color = p.find("COLOR_0");
                for (auto* b : {&m.base, &m.surface, &m.occlusion, &m.normal, &m.emission})
                    if (b->view != noView && !(b->uv ? uv1 : uv0))
                        return false;

                const size_t flags = (tangent ? 1 : 0) | (uv0 ? 2 : 0) | (uv1 ? 4 : 0)
                                   | (color ? 8 : 0) | (p.doubleSided ? 16 : 0)
                                   | (p.generatedNormal ? 32 : 0) | (p.generatedTangent ? 64 : 0);
                primitives.numbers({mesh, ordinal, p.material, flags, vertices.size()/18,
                                    positions.size(), indices.size(), p.indices.size()});
                indices.insert(indices.end(), p.indices.begin(), p.indices.end());
                Bounds retained;
                for (size_t v = 0; v < positions.size(); ++v)
                {
                    const auto& xyz = positions[v];
                    retained.include({xyz[0], xyz[1], xyz[2]});
                    vertices.floats(xyz, 3);
                    vertices.floats(normals[v], 3);
                    vertices.floats(tangent ? tangent->values[v] : Element{}, 4);
                    vertices.floats(uv0 ? uv0->values[v] : Element{}, 2);
                    vertices.floats(uv1 ? uv1->values[v] : Element{}, 2);
                    Element rgba = color ? color->values[v] : Element{1, 1, 1, 1};
                    if (color && color->width == 3)
                        rgba[3] = 1;
                    vertices.floats(rgba, 4);
                }
                primitives.floats(retained.min, 3);
                primitives.floats(retained.max, 3);
                return true;
            }
        };
    }

    bool writeSections(const Scene& scene, const TextureSet& set, Diagnostic& error)
    {
        if (set.views.size() > 256)
            return error.fail("limit", "/textures", "Too many prepared views");
        Geometry g;
        std::vector<size_t> first;
        for (size_t i = 0; i < scene.meshes.size(); ++i)
        {
            first.push_back(g.primitives.size()/14);
            const auto& primitives = scene.meshes[i].primitives;
            for (size_t j = 0; j < primitives.size(); ++j)
                if (!g.append(primitives[j], i, j, set))
                    return error.fail("binding", "/meshes/" + std::to_string(i) + "/primitives/" + std::to_string(j),
                                      "Missing material or required texture coordinates");
        }
        for (const auto& item : scene.instances)
        {
            g.instances.numbers({item.node, item.mesh, first[item.mesh], scene.meshes[item.mesh].primitives.size()});
            g.instances.floats(item.world, 16);
        }

        Words materials, views, levels;
        for (const auto& m : set.materials)
        {
            materials.floats(m.color, 4);
            for (double f : {m.metallic, m.roughness, m.strength, m.scale})
                materials.scalar(f);
            materials.floats(m.emissive, 3);
            materials.scalar(m.cutoff);
            materials.push_back(m.masked);
            for (auto* b : {&m.base, &m.surface, &m.occlusion, &m.normal, &m.emission})
                materials.numbers({b->view, size_t(b->uv), size_t(b->s), size_t(b->t), size_t(b->mag), size_t(b->min)});
        }
        size_t bytes = 0;
        for (const auto& view : set.views)
        {
            const auto& base = view.levels.front();
            views.numbers({view.image, size_t(view.role), base.width, base.height, levels.size()/4, view.levels.size()});
            for (const auto& mip : view.levels)
            {
                const size_t length = mip.pixels.size() * sizeof(Element);
                levels.numbers({mip.width, mip.height, bytes, length});
                bytes += length;
            }
        }
        Words lights;
        for (const auto& light : scene.lights)
        {
            lights.numbers({light.type});
            lights.floats(light.position, 3);
            lights.floats(light.direction, 3);
            lights.floats(light.color, 3);
            lights.scalar(light.intensity);
            lights.scalar(light.range);
            lights.scalar(light.inner);
            lights.scalar(light.outer);
        }
        // The private stream starts with the scene and nine byte lengths.
        // Account for the final header and directory before emitting any bytes.
        Words header;
        header.numbers({scene.scene});
        const Words* sections[] = {&g.vertices, &g.indices, &g.primitives, &g.instances, &materials, &views, &levels};
        size_t total = (lights.empty() ? 576 : 640) + bytes + lights.size() * 4;
        for (auto* section : sections)
        {
            header.numbers({section->size() * 4});
            total += section->size() * 4;
        }
        if (total > 256u << 20)
            return error.fail("limit", "package", "Prepared package exceeds 256 MiB");
        header.numbers({bytes, lights.size() * 4});
        bool ok = header.write();
        for (auto* section : sections)
            ok = ok && section->write();
        for (const auto& view : set.views)
            for (const auto& mip : view.levels)
                ok = ok && std::fwrite(mip.pixels.data(), sizeof(Element), mip.pixels.size(), stdout) == mip.pixels.size();
        return (ok && lights.write() && std::fflush(stdout) == 0) || error.fail("io", "stdout", "Cannot write prepared sections");
    }
}
