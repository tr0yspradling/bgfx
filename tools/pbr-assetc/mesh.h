// Static triangle preparation. All output storage is independent of the source document.
#pragma once

#include <cgltf/cgltf.h>
#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace pbr_assetc
{
    constexpr size_t maxDepth = 64;
    constexpr size_t maxEntries = 65536;
    constexpr size_t maxElements = 1 << 20;
    constexpr size_t maxIndices = 3 * maxElements;
    constexpr size_t maxBufferBytes = 64 << 20;
    constexpr size_t maxJsonBytes = 16 << 20;

    using Vec3 = std::array<double, 3>;
    using Matrix = std::array<double, 16>; // Column-major, column vectors.
    using Element = std::array<float, 4>;

    struct Diagnostic
    {
        const char* code = nullptr;
        std::string at;
        const char* message = nullptr;

        bool fail(const char* reason, std::string path, const char* description)
        {
            code = reason;
            at = std::move(path);
            message = description;
            return false;
        }
    };

    struct Bounds
    {
        static constexpr double inf = std::numeric_limits<double>::infinity();
        Vec3 min{inf, inf, inf};
        Vec3 max{-inf, -inf, -inf};

        void include(const Vec3& point)
        {
            for (size_t i = 0; i < 3; ++i)
            {
                min[i] = std::min(min[i], point[i]);
                max[i] = std::max(max[i], point[i]);
            }
        }

        void extend(const Bounds& other)
        {
            include(other.min);
            include(other.max);
        }
    };

    struct Attribute
    {
        std::string name;
        size_t width;
        std::vector<Element> values;
    };

    struct Primitive
    {
        size_t material;
        std::vector<Attribute> attributes;
        std::vector<uint32_t> indices;
        Bounds bounds;
        bool doubleSided = false;
        bool generatedNormal = false, generatedTangent = false;

        const Attribute* find(std::string_view name) const
        {
            for (const auto& attr : attributes)
                if (attr.name == name)
                    return &attr;
            return nullptr;
        }
    };

    struct Mesh
    {
        std::vector<Primitive> primitives;
        Bounds bounds;
    };

    struct Instance
    {
        size_t node, mesh;
        Matrix world;
        Bounds bounds;
        int parity; // Sign of the composed linear determinant.
    };

    struct Frame
    {
        Vec3 tangent, bitangent, normal;
        int sign;

        Vec3 map(const Vec3& direction, bool back) const;
    };

    struct Light
    {
        uint32_t type; // 0 directional, 1 point, 2 spot.
        Vec3 position, direction, color;
        float intensity, range, inner, outer;
    };

    struct Scene
    {
        size_t scene = 0;
        std::vector<Mesh> meshes;
        std::vector<Instance> instances;
        std::vector<Light> lights;
        Bounds bounds;
    };

    struct Reads
    {
        size_t indices = 0;
        size_t attributes = 0;
    };

    // Resolve the static hierarchy before any element reads, then bound the
    // selected instances after the shared local geometry is available.
    bool collectInstances(const cgltf_data& source, Scene& out, Diagnostic& error);
    bool boundInstances(Scene& out, Diagnostic& error);
    Vec3 worldPosition(const Matrix& world, const Element& point);
    Vec3 worldNormal(const Matrix& world, const Element& normal);

    double dot(const Vec3& a, const Vec3& b);
    Vec3 cross(const Vec3& a, const Vec3& b);
    double length(const Vec3& a);
    bool worldFrame(const Instance& instance, const Element& normal, const Element& tangent, Frame& out);
    bool prepareFrames(const cgltf_data& source, Scene& scene, Diagnostic& error);

    // A source-profile front end supplies one GLB with the chosen default scene.
    bool process(const cgltf_data& source, Scene& out, Reads& reads, Diagnostic& error);
}
