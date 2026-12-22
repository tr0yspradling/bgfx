// Offline per-corner preparation. Keep one local mesh even when instances
// use different winding and tangent handedness.
#include "mesh.h"
#include <meshoptimizer/src/meshoptimizer.h>
#include <cmath>
#include <numeric>

namespace pbr_assetc
{
    namespace
    {
        using std::to_string;
        using Stream = std::vector<Element>;

        Vec3 edge(const Element& a, const Element& b)
        {
            return {double(b[0])-a[0], double(b[1])-a[1], double(b[2])-a[2]};
        }

        Vec3 unit(Vec3 v)
        {
            const double magnitude = length(v);
            for (double& component : v)
                component /= magnitude;
            return v;
        }

        bool validTangent(const Element& t, const Element& n)
        {
            const Vec3 v{t[0], t[1], t[2]};
            return std::abs(dot(v, v) - 1) <= 1e-4
                && std::abs(dot(v, {n[0], n[1], n[2]})) <= 1e-4;
        }

        // Equal source indices guarantee equality in every existing stream.
        // Group only identical new corner values, including the fourth component.
        // Sorting bounds the work even if all triangles share one vertex.
        bool split(Primitive& p, const Stream& corners, const char* name, size_t width,
                   size_t budget, const std::string& path, Diagnostic& error)
        {
            std::vector<uint32_t> order(corners.size());
            std::iota(order.begin(), order.end(), 0u);
            std::sort(order.begin(), order.end(), [&](uint32_t a, uint32_t b)
            {
                return p.indices[a] == p.indices[b] ? corners[a] < corners[b] : p.indices[a] < p.indices[b];
            });

            std::vector<uint32_t> indices(order.size());
            std::vector<uint32_t> originals;
            Attribute added{name, width, {}};
            for (uint32_t i : order)
            {
                if (originals.empty() || originals.back() != p.indices[i] || added.values.back() != corners[i])
                {
                    if (originals.size() == budget)
                        return error.fail("limit", path, "Split vertices exceed the scene budget");
                    originals.push_back(p.indices[i]);
                    added.values.push_back(corners[i]);
                }
                indices[i] = uint32_t(originals.size() - 1);
            }

            for (auto& attr : p.attributes)
            {
                Stream values;
                values.reserve(originals.size());
                for (uint32_t index : originals)
                    values.push_back(attr.values[index]);
                attr.values = std::move(values);
            }
            p.indices = std::move(indices);
            p.attributes.push_back(std::move(added));
            return true;
        }

        bool faces(Primitive& p, size_t budget, const std::string& path, Diagnostic& error)
        {
            const bool flat = !p.find("NORMAL");
            if (flat)
                std::erase_if(p.attributes, [](const Attribute& attr) { return attr.name == "TANGENT"; });
            const auto& positions = p.find("POSITION")->values;
            Stream normals(flat ? p.indices.size() : 0);
            for (size_t i = 0; i < p.indices.size(); i += 3)
            {
                const auto& a = positions[p.indices[i]];
                const Vec3 u = edge(a, positions[p.indices[i+1]]);
                const Vec3 v = edge(a, positions[p.indices[i+2]]);
                const Vec3 face = cross(u, v);
                if (length(face) == 0)
                    return error.fail("degenerate-face", path + "/triangles/" + to_string(i/3), "Zero area triangle");
                if (flat)
                {
                    const Vec3 n = unit(face);
                    normals[i] = normals[i+1] = normals[i+2] = {float(n[0]), float(n[1]), float(n[2]), 1};
                }
            }
            return !flat || split(p, normals, "NORMAL", 3, budget, path, error);
        }

        bool authored(const Primitive& p, const Stream& tangents, const std::string& path, Diagnostic& error)
        {
            const auto& normals = p.find("NORMAL")->values;
            for (size_t i = 0; i < tangents.size(); ++i)
            {
                const auto& t = tangents[i];
                if (t[3] != 1 && t[3] != -1)
                    return error.fail("tangent-sign", path + "/attributes/TANGENT/" + to_string(i),
                                      "Expected tangent sign +1 or -1");
                if (!validTangent(t, normals[i]))
                    return error.fail("tangent", path + "/attributes/TANGENT/" + to_string(i),
                                      "Expected a unit tangent orthogonal to the normal");
            }
            for (size_t i = 0; i < p.indices.size(); i += 3)
            {
                const float sign = tangents[p.indices[i]][3];
                if (sign != tangents[p.indices[i+1]][3] || sign != tangents[p.indices[i+2]][3])
                    return error.fail("tangent-sign", path + "/triangles/" + to_string(i/3),
                                      "Mixed tangent signs within a triangle");
            }
            return true;
        }

        bool generate(Primitive& p, int set, size_t budget, const std::string& path, Diagnostic& error)
        {
            const Attribute* uv = p.find("TEXCOORD_" + to_string(set));
            if (!uv)
                return error.fail("missing-uv", path + "/attributes", "Missing normal map coordinates");
            const auto& tex = uv->values;
            const auto& positions = p.find("POSITION")->values;
            // The decoder allows small length errors in supplied normals.
            // Projecting with a nonunit normal biases a smoothed tangent.
            Stream normals = p.find("NORMAL")->values;
            for (auto& value : normals)
            {
                const Vec3 n = unit({value[0], value[1], value[2]});
                for (size_t k = 0; k < 3; ++k)
                    value[k] = float(n[k]);
            }
            const auto& indices = p.indices;
            for (size_t i = 0; i < indices.size(); i += 3)
            {
                const Element& a = tex[indices[i]];
                const Vec3 u = edge(a, tex[indices[i+1]]), v = edge(a, tex[indices[i+2]]);
                const double det = u[0]*v[1] - u[1]*v[0];
                const float rounded = float(u[0])*float(v[1]) - float(u[1])*float(v[0]);
                if (!std::isfinite(rounded) || det * rounded <= 0)
                    return error.fail("degenerate-uv", path + "/triangles/" + to_string(i/3),
                                      "Normal map UV orientation is undefined or unstable");
            }

            static_assert(sizeof(Element) == 4 * sizeof(float));
            Stream corners(indices.size());
            meshopt_generateTangents(corners.front().data(), indices.data(), indices.size(),
                                     positions.front().data(), positions.size(), sizeof(Element),
                                     normals.front().data(), sizeof(Element), tex.front().data(), sizeof(Element),
                                     meshopt_TangentCompatible | meshopt_TangentZeroFallback);
            for (size_t i = 0; i < corners.size(); ++i)
            {
                const auto& t = corners[i];
                if ((t[3] != 1 && t[3] != -1) || !validTangent(t, normals[indices[i]]))
                    return error.fail("tangent", path + "/triangles/" + to_string(i/3),
                                      "Cannot construct an orthonormal tangent frame");
            }
            return split(p, corners, "TANGENT", 4, budget, path, error);
        }
    }

    bool prepareFrames(const cgltf_data& source, Scene& scene, Diagnostic& error)
    {
        size_t budget = maxElements;
        for (size_t i = 0; i < scene.meshes.size(); ++i)
        {
            auto& primitives = scene.meshes[i].primitives;
            for (size_t j = 0; j < primitives.size(); ++j)
            {
                const auto path = "/meshes/" + to_string(i) + "/primitives/" + to_string(j);
                auto& p = primitives[j];
                const auto* material = source.meshes[i].primitives[j].material;
                p.doubleSided = material && material->double_sided;
                p.generatedNormal = !p.find("NORMAL");
                if (!faces(p, budget, path, error))
                    return false;
                // Flat normals invalidate even an authored tangent.
                p.generatedTangent = !p.find("TANGENT") && material && material->normal_texture.texture;
                if (const auto* t = p.find("TANGENT"))
                {
                    if (!authored(p, t->values, path, error))
                        return false;
                }
                else if (material && material->normal_texture.texture
                         && !generate(p, material->normal_texture.texcoord, budget, path, error))
                    return false;
                const size_t count = p.attributes.front().values.size();
                if (count > budget)
                    return error.fail("limit", path, "Prepared vertices exceed the scene budget");
                budget -= count;
            }
        }
        return true;
    }

    bool worldFrame(const Instance& instance, const Element& normal, const Element& tangent, Frame& out)
    {
        const auto& m = instance.world;
        const Vec3 n = worldNormal(m, normal);
        Vec3 u;
        for (size_t i = 0; i < 3; ++i)
            u[i] = m[i]*tangent[0] + m[i+4]*tangent[1] + m[i+8]*tangent[2];
        // The double cross projects the transformed direction onto the tangent plane.
        const Vec3 projected = cross(cross(n, u), n);
        if (!(length(projected) > 32 * std::numeric_limits<double>::epsilon() * length(u)))
            return false;
        const Vec3 t = unit(projected);
        const int sign = instance.parity * int(tangent[3]);
        Vec3 b = cross(n, t);
        for (double& component : b)
            component *= sign;
        out = {t, b, n, sign};
        return true;
    }

    Vec3 Frame::map(const Vec3& direction, bool back) const
    {
        Vec3 result;
        for (size_t i = 0; i < 3; ++i)
        {
            const double value = tangent[i]*direction[0] + bitangent[i]*direction[1] + normal[i]*direction[2];
            result[i] = back ? -value : value;
        }
        return result;
    }
}
