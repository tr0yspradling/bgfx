// Static node hierarchy and conservative instance bounds.
#include "mesh.h"
#include <cmath>

namespace pbr_assetc
{
    double dot(const Vec3& a, const Vec3& b)
    {
        return a[0]*b[0] + a[1]*b[1] + a[2]*b[2];
    }

    Vec3 cross(const Vec3& a, const Vec3& b)
    {
        return {a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2], a[0]*b[1] - a[1]*b[0]};
    }

    double length(const Vec3& a)
    {
        return std::sqrt(dot(a, a));
    }

    namespace
    {
        constexpr Matrix identity{1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1};
        constexpr double unitTolerance = 1e-6;

        Vec3 axis(const Matrix& m, size_t column)
        {
            return {m[4*column], m[4*column+1], m[4*column+2]};
        }

        // Compare volume to axis lengths so unequal scales alone never fail.
        int orientation(const Matrix& m)
        {
            const Vec3 a = axis(m, 0), b = axis(m, 1), c = axis(m, 2);
            const double volume = dot(a, cross(b, c));
            const double limit = 32 * std::numeric_limits<double>::epsilon() * length(a) * length(b) * length(c);
            return std::abs(volume) <= limit ? 0 : (volume < 0 ? -1 : 1);
        }

        bool representable(double value)
        {
            return std::abs(value) <= std::numeric_limits<float>::max();
        }

        Matrix compose(const Matrix& parent, const Matrix& local)
        {
            Matrix world{};
            for (size_t c = 0; c < 4; ++c)
                for (size_t r = 0; r < 4; ++r)
                    for (size_t k = 0; k < 4; ++k)
                        world[4*c+r] += parent[4*k+r] * local[4*c+k];
            return world;
        }

        bool appendLight(const cgltf_light& src, const Matrix& world, Scene& out,
                         const std::string& path, Diagnostic& error)
        {
            const bool sun = src.type == cgltf_light_type_directional;
            const bool spot = src.type == cgltf_light_type_spot;
            const auto sameClass = [sun](const Light& light) { return (light.type == 0) == sun; };
            if (std::count_if(out.lights.begin(), out.lights.end(), sameClass) >= (sun ? 1 : 8))
                return error.fail("light-limit", path, sun ? "Maximum 1 directional light per scene"
                                                           : "Maximum 8 point and spot lights combined per scene");

            // Check the parsed float angles, including cosine rounding on the runtime path.
            if (spot && !(std::cos(src.spot_inner_cone_angle) > std::cos(src.spot_outer_cone_angle)))
                return error.fail("light-cone", path, "Cone cosines must remain distinct in float32");

            Vec3 direction{0, 0, -1};
            if (src.type != cgltf_light_type_point)
            {
                direction = axis(world, 2);
                const double magnitude = length(direction);
                for (auto& component : direction)
                    component /= -magnitude;
            }
            out.lights.push_back({sun ? 0u : spot ? 2u : 1u, axis(world, 3), direction,
                                  {src.color[0], src.color[1], src.color[2]}, src.intensity, src.range,
                                  spot ? src.spot_inner_cone_angle : 0.f, spot ? src.spot_outer_cone_angle : 0.f});
            return true;
        }

        bool localMatrix(const cgltf_node& node, Matrix& m, const std::string& path, Diagnostic& error)
        {
            if (node.has_matrix)
            {
                if (node.has_translation || node.has_rotation || node.has_scale)
                    return error.fail("matrix", path, "Matrix and TRS are mutually exclusive");
                std::copy_n(node.matrix, m.size(), m.begin());
                if (!std::all_of(m.begin(), m.end(), representable))
                    return error.fail("transform", path, "Nonfinite matrix");
                if (m[3] != 0 || m[7] != 0 || m[11] != 0 || m[15] != 1)
                    return error.fail("matrix", path, "Expected an affine matrix");
                if (!orientation(m))
                    return error.fail("singular", path, "Singular local matrix");
                for (size_t i = 0; i < 3; ++i)
                {
                    const Vec3 a = axis(m, i), b = axis(m, (i+1)%3);
                    if (std::abs(dot(a, b)) > unitTolerance * length(a) * length(b))
                        return error.fail("matrix", path, "Local matrix contains shear");
                }
                return true;
            }

            // cgltf supplies identity defaults. Remove small unit-length rounding
            // errors before applying the per-axis scale to the rotation columns.
            const double x = node.rotation[0], y = node.rotation[1], z = node.rotation[2], w = node.rotation[3];
            const double norm2 = x*x + y*y + z*z + w*w;
            if (!std::isfinite(norm2) || std::abs(norm2 - 1) > unitTolerance)
                return error.fail("rotation", path + "/rotation", "Expected a unit quaternion");
            const double t = 2 / norm2;
            m = {1-t*(y*y+z*z), t*(x*y+w*z), t*(x*z-w*y), 0,
                 t*(x*y-w*z), 1-t*(x*x+z*z), t*(y*z+w*x), 0,
                 t*(x*z+w*y), t*(y*z-w*x), 1-t*(x*x+y*y), 0,
                 node.translation[0], node.translation[1], node.translation[2], 1};
            for (size_t c = 0; c < 3; ++c)
            {
                if (!std::isfinite(node.scale[c]) || !std::isfinite(node.translation[c]))
                    return error.fail("transform", path, "Nonfinite translation or scale");
                if (node.scale[c] == 0)
                    return error.fail("singular", path, "Zero scale");
                for (size_t r = 0; r < 3; ++r)
                    m[4*c+r] *= node.scale[c];
            }
            return true;
        }

        Vec3 transformPoint(const Matrix& m, const Vec3& p)
        {
            Vec3 result = axis(m, 3);
            for (size_t r = 0; r < 3; ++r)
                result[r] += m[r]*p[0] + m[4+r]*p[1] + m[8+r]*p[2];
            return result;
        }
    }

    bool collectInstances(const cgltf_data& source, Scene& out, Diagnostic& error)
    {
        if (!source.scene)
            return error.fail("scene", "/scenes", "Missing selected scene");
        out.scene = size_t(source.scene - source.scenes);
        std::vector<bool> visited(source.nodes_count);
        auto visit = [&](auto& self, const cgltf_node& node, const Matrix& parent, size_t depth, bool selected) -> bool
        {
            const size_t id = size_t(&node - source.nodes);
            const std::string path = "/nodes/" + std::to_string(id);
            if (depth > maxDepth)
                return error.fail("depth", path, "Node hierarchy exceeds depth limit");
            if (visited[id])
                return error.fail("parent", path, "Repeated node in hierarchy");
            visited[id] = true;

            Matrix local;
            if (!localMatrix(node, local, path, error))
                return false;
            const Matrix world = compose(parent, local);
            if (!std::all_of(world.begin(), world.end(), representable))
                return error.fail("transform", path, "World transform exceeds float range");
            Matrix rounded;
            for (size_t i = 0; i < world.size(); ++i)
                rounded[i] = static_cast<float>(world[i]);
            const int sign = orientation(world);
            if (!sign || orientation(rounded) != sign)
                return error.fail("singular", path, "World transform loses orientation or invertibility");
            if (selected && node.light && !appendLight(*node.light, world, out,
                    path + "/extensions/KHR_lights_punctual/light", error))
                return false;
            if (selected && node.mesh)
                out.instances.push_back({id, size_t(node.mesh - source.meshes), world, {}, sign});
            for (size_t i = 0; i < node.children_count; ++i)
                if (!self(self, *node.children[i], world, depth + 1, selected))
                    return false;
            return true;
        };

        for (size_t i = 0; i < source.scene->nodes_count; ++i)
            if (!visit(visit, *source.scene->nodes[i], identity, 1, true))
                return false;
        // cgltf enforces single parentage. After visiting every remaining root,
        // each unseen component must contain a cycle, even outside the scene.
        for (size_t i = 0; i < source.nodes_count; ++i)
            if (!visited[i] && !source.nodes[i].parent && !visit(visit, source.nodes[i], identity, 1, false))
                return false;
        for (size_t i = 0; i < source.nodes_count; ++i)
            if (!visited[i])
                return error.fail("cycle", "/nodes/" + std::to_string(i), "Node belongs to a rootless component");
        if (out.instances.empty())
            return error.fail("empty-scene", "/scenes/" + std::to_string(out.scene), "No mesh instances in scene");
        return true;
    }

    bool boundInstances(Scene& out, Diagnostic& error)
    {
        for (Instance& instance : out.instances)
        {
            const Bounds& local = out.meshes[instance.mesh].bounds;
            for (unsigned corner = 0; corner < 8; ++corner)
            {
                Vec3 p;
                for (size_t i = 0; i < 3; ++i)
                    p[i] = (corner & (1u << i)) ? local.max[i] : local.min[i];
                const Vec3 position = transformPoint(instance.world, p);
                if (!std::all_of(position.begin(), position.end(), representable))
                    return error.fail("transform", "/nodes/" + std::to_string(instance.node), "Bounds exceed float range");
                instance.bounds.include(position);
            }
            out.bounds.extend(instance.bounds);
        }
        return true;
    }

    Vec3 worldPosition(const Matrix& world, const Element& point)
    {
        return transformPoint(world, {point[0], point[1], point[2]});
    }

    Vec3 worldNormal(const Matrix& world, const Element& normal)
    {
        // The cofactor matrix equals determinant times inverse transpose.
        // Normalization cancels its magnitude but must preserve reflections.
        const Vec3 a = axis(world, 0), b = axis(world, 1), c = axis(world, 2);
        const Vec3 x = cross(b, c), y = cross(c, a), z = cross(a, b);
        Vec3 n;
        for (size_t i = 0; i < 3; ++i)
            n[i] = x[i]*normal[0] + y[i]*normal[1] + z[i]*normal[2];
        const double scale = std::copysign(length(n), dot(a, x));
        for (double& component : n)
            component /= scale;
        return n;
    }
}
