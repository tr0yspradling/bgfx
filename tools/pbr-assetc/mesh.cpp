// Validate every layout first, then every index. Only then decode vertex streams.
#include "mesh.h"
#include <bit>
#include <cmath>
#include <cstring>
#include <numeric>
#include <string_view>

namespace pbr_assetc
{
    namespace
    {
        using std::to_string;
        static_assert(std::endian::native == std::endian::little);
        static_assert(sizeof(float) == 4 && std::numeric_limits<float>::is_iec559);

        std::string accessorPath(const cgltf_data& src, const cgltf_accessor& a)
        {
            return "/accessors/" + to_string(&a - src.accessors);
        }

        bool attributeFormat(std::string_view name, const cgltf_accessor& a)
        {
            const bool floating = a.component_type == cgltf_component_type_r_32f && !a.normalized;
            const bool normalized = a.normalized && (a.component_type == cgltf_component_type_r_8u
                                                 || a.component_type == cgltf_component_type_r_16u);
            if (name == "POSITION")
                return floating && a.type == cgltf_type_vec3 && a.has_min && a.has_max;
            if (name == "NORMAL")
                return floating && a.type == cgltf_type_vec3;
            if (name == "TANGENT")
                return floating && a.type == cgltf_type_vec4;
            if (name == "TEXCOORD_0" || name == "TEXCOORD_1")
                return (floating || normalized) && a.type == cgltf_type_vec2;
            return name == "COLOR_0" && (floating || normalized)
                && (a.type == cgltf_type_vec3 || a.type == cgltf_type_vec4);
        }

        enum class Use { None, Index, Vertex };

        struct Budget
        {
            size_t vertices = maxElements;
            size_t indices = maxIndices;
            size_t primitives = maxEntries;
        };

        bool planPrimitive(const cgltf_data& src, const cgltf_primitive& p, const std::string& path,
                           Budget& remaining, std::vector<Use>& usage, Diagnostic& error)
        {
            if (p.type != cgltf_primitive_type_triangles || !p.attributes_count || p.attributes_count > 6)
                return error.fail("topology", path, "Expected static triangles with one to six attributes");
            size_t count = 0;
            bool uv0 = false, uv1 = false;
            for (size_t i = 0; i < p.attributes_count; ++i)
            {
                const auto& attr = p.attributes[i];
                const auto& a = *attr.data;
                const std::string_view name(attr.name);
                if (!attributeFormat(name, a))
                    return error.fail("attribute-type", accessorPath(src, a), "Unsupported attribute layout");
                for (size_t j = 0; j < i; ++j)
                    if (name == p.attributes[j].name)
                        return error.fail("attribute-type", path + "/attributes", "Duplicate attribute");
                if (name == "POSITION")
                    count = a.count;
                uv0 |= name == "TEXCOORD_0";
                uv1 |= name == "TEXCOORD_1";
                usage[&a - src.accessors] = Use::Vertex;
            }
            if (!count || count > maxElements)
                return error.fail("position", path + "/attributes/POSITION", "Invalid position count");
            if (uv1 && !uv0)
                return error.fail("missing-uv", path + "/attributes", "Texture coordinates must start at set zero");
            for (size_t i = 0; i < p.attributes_count; ++i)
            {
                const auto& a = *p.attributes[i].data;
                if (a.count != count)
                    return error.fail("attribute-count", accessorPath(src, a) + "/count", "Vertex counts differ");
            }

            size_t indices = count;
            if (p.indices)
            {
                const auto& a = *p.indices;
                if (a.type != cgltf_type_scalar || a.normalized
                    || (a.component_type != cgltf_component_type_r_8u
                     && a.component_type != cgltf_component_type_r_16u
                     && a.component_type != cgltf_component_type_r_32u))
                    return error.fail("index-type", accessorPath(src, a), "Expected unnormalized unsigned scalar indices");
                usage[&a - src.accessors] = Use::Index;
                indices = a.count;
            }
            if (!indices || indices % 3)
                return error.fail("triangle-count", path, "Triangle list needs a positive multiple of three indices");
            if (count > remaining.vertices || indices > remaining.indices || !remaining.primitives)
                return error.fail("limit", path, "Total mesh budget exceeded");
            remaining.vertices -= count;
            remaining.indices -= indices;
            --remaining.primitives;
            return true;
        }

        bool layouts(const cgltf_data& src, const std::vector<Use>& usage, Diagnostic& error)
        {
            std::vector<Use> views(src.buffer_views_count);
            for (size_t i = 0; i < src.buffer_views_count; ++i)
            {
                const auto& v = src.buffer_views[i];
                if (v.buffer != src.buffers || !v.size || v.offset > v.buffer->size || v.size > v.buffer->size - v.offset)
                    return error.fail("view-range", "/bufferViews/" + to_string(i), "View outside the buffer");
                if (v.stride && (v.stride > 252 || v.stride % 4))
                    return error.fail("stride", "/bufferViews/" + to_string(i) + "/byteStride",
                                      "Stride must be a multiple of four up to 252 bytes");
            }
            for (size_t i = 0; i < src.accessors_count; ++i)
            {
                const auto& a = src.accessors[i];
                const auto at = accessorPath(src, a);
                if (!a.buffer_view || a.is_sparse || a.type < cgltf_type_scalar || a.type > cgltf_type_vec4
                    || !a.count || a.count > maxElements)
                    return error.fail("accessor", at, "Expected a bounded dense scalar or vector");
                if ((a.component_type == cgltf_component_type_r_32u && usage[i] != Use::Index)
                    || (a.component_type == cgltf_component_type_r_32f && a.normalized))
                    return error.fail("accessor-type", at, "Only indices may use uint32 and floats cannot be normalized");
                const auto& v = *a.buffer_view;
                const size_t id = &v - src.buffer_views;
                const auto view = "/bufferViews/" + to_string(id);
                const size_t component = cgltf_component_size(a.component_type);
                const size_t width = component * cgltf_num_components(a.type);
                const bool vertex = usage[i] == Use::Vertex;
                if (usage[i] != Use::None)
                {
                    const auto target = vertex ? cgltf_buffer_view_type_vertices : cgltf_buffer_view_type_indices;
                    if ((v.type && v.type != target) || (views[id] != Use::None && views[id] != usage[i]))
                        return error.fail("view-use", view, "View cannot mix index and vertex data");
                    if ((!vertex && v.stride) || (vertex && !v.stride && views[id] == Use::Vertex))
                        return error.fail("stride", view + "/byteStride", "Shared vertices need stride, indices must be packed");
                    views[id] = usage[i];
                }
                if (!component || a.offset % component || v.offset % component || (vertex && a.offset % 4))
                    return error.fail("alignment", at + "/byteOffset", "Misaligned element offset");
                if (a.stride < width || a.stride % component || (vertex && a.stride % 4))
                    return error.fail("stride", view + "/byteStride", "Stride is too small or misaligned");
                // Prove offset + (count-1)*stride + width <= size without first
                // forming the product or a pointer. No padding follows the last element.
                if (a.offset > v.size || width > v.size - a.offset
                    || a.count - 1 > (v.size - a.offset - width) / a.stride)
                    return error.fail("accessor-range", at, "Last element exceeds the view");
            }
            return true;
        }

        template<typename T>
        T read(const uint8_t* bytes)
        {
            T value;
            std::memcpy(&value, bytes, sizeof(T));
            return value;
        }

        const uint8_t* element(const cgltf_data& src, const cgltf_accessor& a, size_t i, size_t& reads)
        {
            ++reads;
            return static_cast<const uint8_t*>(src.bin) + a.buffer_view->offset + a.offset + i * a.stride;
        }

        bool checkBound(const cgltf_accessor& a, const std::string& at, size_t k,
                        double low, double high, Diagnostic& error)
        {
            if (a.has_min && low != a.min[k])
                return error.fail("bounds", at + "/min", "Declared minimum differs from decoded data");
            if (a.has_max && high != a.max[k])
                return error.fail("bounds", at + "/max", "Declared maximum differs from decoded data");
            return true;
        }

        bool decodeIndices(const cgltf_data& src, const cgltf_primitive& p, Primitive& out,
                           Reads& reads, Diagnostic& error)
        {
            const size_t vertices = p.attributes[0].data->count; // Equal counts proven in planPrimitive.
            if (!p.indices)
            {
                out.indices.resize(vertices);
                std::iota(out.indices.begin(), out.indices.end(), 0u);
                return true;
            }
            const auto& a = *p.indices;
            const auto at = accessorPath(src, a);
            const uint32_t restart = a.stride == 1 ? UINT8_MAX : a.stride == 2 ? UINT16_MAX : UINT32_MAX;
            uint32_t low = UINT32_MAX, high = 0;
            out.indices.reserve(a.count);
            for (size_t i = 0; i < a.count; ++i)
            {
                const auto* bytes = element(src, a, i, reads.indices);
                const uint32_t value = a.stride == 1 ? *bytes : a.stride == 2 ? read<uint16_t>(bytes) : read<uint32_t>(bytes);
                if (value == restart)
                    return error.fail("restart", at + "/" + to_string(i), "Reserved primitive restart value");
                if (value >= vertices)
                    return error.fail("index-range", at + "/" + to_string(i), "Index exceeds the vertex array");
                out.indices.push_back(value);
                low = std::min(low, value);
                high = std::max(high, value);
            }
            return checkBound(a, at, 0, low, high, error);
        }

        bool decodeAttribute(const cgltf_data& src, const cgltf_attribute& attr, Primitive& out,
                             Reads& reads, Diagnostic& error)
        {
            const auto& a = *attr.data;
            const auto at = accessorPath(src, a);
            const size_t n = cgltf_num_components(a.type);
            const size_t bytes = cgltf_component_size(a.component_type);
            const bool color = attr.type == cgltf_attribute_type_color;
            Attribute stream{attr.name, color ? 4 : n, {}};
            stream.values.reserve(a.count);
            Element low{}, high{};
            for (size_t i = 0; i < a.count; ++i)
            {
                const auto* base = element(src, a, i, reads.attributes);
                Element value{0, 0, 0, 1};
                for (size_t k = 0; k < n; ++k)
                {
                    const auto* ptr = base + k * bytes;
                    const float raw = bytes == 1 ? *ptr : bytes == 2 ? read<uint16_t>(ptr) : read<float>(ptr);
                    if (!std::isfinite(raw))
                        return error.fail("nonfinite", at + "/" + to_string(i), "Nonfinite vertex component");
                    // Bounds are on the stored values, before normalization.
                    low[k] = i ? std::min(low[k], raw) : raw;
                    high[k] = i ? std::max(high[k], raw) : raw;
                    value[k] = bytes == 1 ? raw / 255.0f : bytes == 2 ? raw / 65535.0f : raw;
                    if (color)
                        value[k] = std::clamp(value[k], 0.0f, 1.0f);
                }
                if (attr.type == cgltf_attribute_type_position)
                    out.bounds.include({value[0], value[1], value[2]});
                if (attr.type == cgltf_attribute_type_normal)
                {
                    const double x = value[0], y = value[1], z = value[2];
                    if (std::abs(x*x + y*y + z*z - 1) > 1e-4)
                        return error.fail("normal", at + "/" + to_string(i), "Expected a unit normal");
                }
                stream.values.push_back(value);
            }
            for (size_t k = 0; k < n; ++k)
                if (!checkBound(a, at, k, low[k], high[k], error))
                    return false;
            out.attributes.push_back(std::move(stream));
            return true;
        }
    }

    bool process(const cgltf_data& src, Scene& out, Reads& reads, Diagnostic& error)
    {
        if (src.buffers_count != 1 || src.buffers[0].uri || !src.bin || src.buffers[0].size > maxBufferBytes
            || src.bin_size < src.buffers[0].size || src.bin_size - src.buffers[0].size > 3)
            return error.fail("buffer-length", "/buffers", "Expected one bounded binary buffer");
        if (src.nodes_count > maxEntries || src.meshes_count > maxEntries || src.accessors_count > maxEntries
            || src.buffer_views_count > maxEntries)
            return error.fail("limit", "document", "Too many objects");

        Scene scene;
        if (!collectInstances(src, scene, error))
            return false;
        Budget budget;
        std::vector<Use> usage(src.accessors_count);
        for (size_t i = 0; i < src.meshes_count; ++i)
        {
            const auto& mesh = src.meshes[i];
            const auto path = "/meshes/" + to_string(i) + "/primitives";
            if (!mesh.primitives_count)
                return error.fail("topology", path, "Expected at least one primitive");
            for (size_t j = 0; j < mesh.primitives_count; ++j)
                if (!planPrimitive(src, mesh.primitives[j], path + "/" + to_string(j), budget, usage, error))
                    return false;
        }
        if (!layouts(src, usage, error))
            return false;

        scene.meshes.resize(src.meshes_count);
        for (size_t i = 0; i < src.meshes_count; ++i)
        {
            const auto& mesh = src.meshes[i];
            auto& primitives = scene.meshes[i].primitives;
            primitives.resize(mesh.primitives_count);
            for (size_t j = 0; j < primitives.size(); ++j)
                if (!decodeIndices(src, mesh.primitives[j], primitives[j], reads, error))
                    return false;
        }
        for (size_t i = 0; i < src.meshes_count; ++i)
        {
            auto& mesh = scene.meshes[i];
            for (size_t j = 0; j < mesh.primitives.size(); ++j)
            {
                const auto& p = src.meshes[i].primitives[j];
                auto& primitive = mesh.primitives[j];
                primitive.material = p.material ? size_t(p.material - src.materials) : src.materials_count;
                for (size_t k = 0; k < p.attributes_count; ++k)
                    if (!decodeAttribute(src, p.attributes[k], primitive, reads, error))
                        return false;
                mesh.bounds.extend(primitive.bounds);
            }
        }
        if (!boundInstances(scene, error))
            return false;
        out = std::move(scene);
        return true;
    }
}
