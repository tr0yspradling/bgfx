// Private inspection stage. The source-profile reader supplies a single bounded,
// self-contained GLB on stdin. No file or URI resolution happens in this process.
#define CGLTF_IMPLEMENTATION
#include "mesh.h"
#include "sections.h"
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string_view>

namespace
{
    using namespace pbr_assetc;

    bool inspect(Scene& scene, Reads& reads, Diagnostic& error, bool tangents, TextureSet* textures)
    {
        uint32_t header[5];
        if (std::fread(header, 1, sizeof(header), stdin) != sizeof(header) || header[2] < sizeof(header)
            || header[2] > maxBufferBytes + maxJsonBytes + 28 || header[3] > maxJsonBytes)
            return error.fail("container", "header", "Expected a bounded binary glTF input");
        std::vector<uint8_t> bytes(header[2]);
        std::memcpy(bytes.data(), header, sizeof(header));
        const size_t rest = bytes.size() - sizeof(header);
        if (std::fread(bytes.data() + sizeof(header), 1, rest, stdin) != rest
            || std::fgetc(stdin) != EOF || std::ferror(stdin))
            return error.fail("container", "header.length", "Input length differs from declaration");

        cgltf_options options{};
        options.type = cgltf_file_type_glb;
        cgltf_data* source = nullptr;
        if (cgltf_parse(&options, bytes.data(), bytes.size(), &source) != cgltf_result_success)
            return error.fail("structure", "document", "Cannot parse the core scene");
        const bool ok = process(*source, scene, reads, error)
                     && (!(tangents || textures) || prepareFrames(*source, scene, error))
                     && (!textures || prepareTextures(*source, *textures, error));
        cgltf_free(source);
        return ok;
    }

    template<class Emit>
    void array(size_t count, Emit emit)
    {
        std::putchar('[');
        for (size_t i = 0; i < count; ++i)
        {
            if (i)
                std::putchar(',');
            emit(i);
        }
        std::putchar(']');
    }

    template<class Vector>
    void numbers(const Vector& v, size_t count)
    {
        array(count, [&](size_t i) { std::printf("%.17g", double(v[i])); });
    }

    void bounds(const Bounds& box)
    {
        array(2, [&](size_t i) { numbers(i ? box.max : box.min, 3); });
    }

    // The processor retains complete local streams. Inspection is bounded even
    // for a large mesh referenced by many nodes.
    constexpr size_t sampleVertices = 8, sampleIndices = 12;

    void primitive(const Primitive& p, bool tangents)
    {
        const size_t count = p.attributes.front().values.size();
        std::printf(R"({"material":%zu,"vertex_count":%zu,"index_count":%zu,"bounds":)",
                    p.material, count, p.indices.size());
        bounds(p.bounds);
        if (tangents)
            std::printf(R"(,"double_sided":%s)", p.doubleSided ? "true" : "false");
        std::printf(R"(,"indices":)");
        numbers(p.indices, std::min(sampleIndices, p.indices.size()));
        std::printf(R"(,"attributes":{)");
        for (size_t i = 0; i < p.attributes.size(); ++i)
        {
            const auto& attr = p.attributes[i];
            std::printf(R"(%s"%s":)", i ? "," : "", attr.name.c_str());
            array(std::min(sampleVertices, count), [&](size_t j) { numbers(attr.values[j], attr.width); });
        }
        std::printf("}}");
    }

    using Samples = std::vector<std::vector<Frame>>;

    // Finish the bounded projection checks before writing any JSON.
    bool sampleFrames(const Scene& scene, Samples& samples, Diagnostic& error)
    {
        samples.resize(scene.instances.size());
        for (size_t i = 0; i < scene.instances.size(); ++i)
        {
            const auto& item = scene.instances[i];
            const auto& p = scene.meshes[item.mesh].primitives.front();
            const Attribute* tangents = p.find("TANGENT");
            if (!tangents)
                continue;
            const auto& normals = p.find("NORMAL")->values;
            samples[i].resize(std::min(sampleVertices, normals.size()));
            for (size_t j = 0; j < samples[i].size(); ++j)
                if (!worldFrame(item, normals[j], tangents->values[j], samples[i][j]))
                    return error.fail("world-tangent", "/nodes/" + std::to_string(item.node),
                                      "World tangent projection lost precision");
        }
        return true;
    }

    void emitFrames(const std::vector<Frame>& frames, bool doubleSided, const Vec3& probe)
    {
        if (frames.empty())
            return;
        std::printf(R"(,"frames":)");
        array(frames.size(), [&](size_t j)
        {
            const Frame& frame = frames[j];
            std::printf(R"({"sign":%d,"tangent":)", frame.sign);
            numbers(frame.tangent, 3);
            std::printf(R"(,"bitangent":)");
            numbers(frame.bitangent, 3);
            std::printf(R"(,"front":)");
            numbers(frame.map(probe, false), 3);
            if (doubleSided)
            {
                std::printf(R"(,"back":)");
                numbers(frame.map(probe, true), 3);
            }
            std::putchar('}');
        });
    }

    const char* jsonBool(bool value)
    {
        return value ? "true" : "false";
    }

    void emitTextures(const Scene& scene, const TextureSet& set, const Inspection& result)
    {
        std::printf(R"(,"scene":{"scene":%zu,"lod":%.17g,"pixels":%zu,"max_pixels":%zu,"max_probes":%zu,)",
                    scene.scene, result.lod, set.decodedPixels, maxPixels, maxProbes);
        std::printf(R"("truncated":%s,"normal_fallbacks":%zu,"views":)", jsonBool(result.truncated), result.fallbacks);
        array(set.views.size(), [&](size_t i)
        {
            const auto& view = set.views[i];
            const auto& base = view.levels.front();
            const char* role = view.role == Role::Color ? "color" : view.role == Role::Normal ? "normal" : "data";
            std::printf(R"({"image":%zu,"role":"%s","width":%u,"height":%u,"levels":%zu})",
                        view.image, role, base.width, base.height, view.levels.size());
        });
        std::printf(R"(,"probes":)");
        array(result.probes.size(), [&](size_t i)
        {
            const auto& p = result.probes[i];
            std::printf(R"({"node":%zu,"mesh":%zu,"primitive":%zu,"vertex":%zu,"material":%zu,"base_color":)",
                        p.node, p.mesh, p.primitive, p.vertex, p.material);
            numbers(p.base, 4);
            std::printf(R"(,"roughness":%.17g,"metallic":%.17g,"occlusion":%.17g,"emissive":)",
                        p.roughness, p.metallic, p.occlusion);
            numbers(p.emissive, 3);
            std::printf(R"(,"normal_fallback":%s,"normal_ts":)", jsonBool(p.fallback));
            numbers(p.direction, 3);
            auto face = [&](const Vec3& normal)
            {
                std::printf(R"({"color":%s,"shadow":%s,"normal":)", jsonBool(p.colorCovered), jsonBool(p.shadowCovered));
                numbers(normal, 3);
                std::putchar('}');
            };
            std::printf(R"(,"front":)");
            face(p.front);
            std::printf(R"(,"back":)");
            if (p.doubleSided)
                face(p.back);
            else
                std::printf("null");
            std::putchar('}');
        });
        std::putchar('}');
    }

    void emitScene(const Scene& scene, const Samples& samples, const Vec3& probe)
    {
        std::printf(R"(,"scene":{"scene":%zu,"bounds":)", scene.scene);
        bounds(scene.bounds);
        std::printf(R"(,"meshes":)");
        array(scene.meshes.size(), [&](size_t i)
        {
            const auto& mesh = scene.meshes[i];
            std::printf(R"({"bounds":)");
            bounds(mesh.bounds);
            std::printf(R"(,"primitives":)");
            array(mesh.primitives.size(), [&](size_t j) { primitive(mesh.primitives[j], !samples.empty()); });
            std::putchar('}');
        });
        std::printf(R"(,"instances":)");
        array(scene.instances.size(), [&](size_t i)
        {
            const auto& item = scene.instances[i];
            std::printf(R"({"node":%zu,"mesh":%zu,"world":)", item.node, item.mesh);
            numbers(item.world, 16);
            std::printf(R"(,"bounds":)");
            bounds(item.bounds);
            const Primitive& first = scene.meshes[item.mesh].primitives.front();
            if (!samples.empty())
            {
                std::printf(R"(,"front_face":"%s")", item.parity < 0 ? "cw" : "ccw");
                emitFrames(samples[i], first.doubleSided, probe);
            }
            for (const auto& attr : first.attributes)
            {
                const bool position = attr.name == "POSITION";
                if (position || attr.name == "NORMAL")
                {
                    std::printf(R"(,"%s":)", position ? "positions" : "normals");
                    array(std::min(sampleVertices, attr.values.size()), [&](size_t j)
                    {
                        numbers((position ? worldPosition : worldNormal)(item.world, attr.values[j]), 3);
                    });
                }
            }
            std::putchar('}');
        });
        std::putchar('}');
    }
}

int main(int argc, char** argv)
{
    const bool tangents = argc == 5 && std::string_view(argv[1]) == "--tangents";
    const bool textures = argc == 3 && std::string_view(argv[1]) == "--textures";
    const bool sections = argc == 2 && std::string_view(argv[1]) == "--sections";
    Inspection result;
    Vec3 probe{};
    if (textures)
    {
        char* end;
        result.lod = std::strtod(argv[2], &end);
        if (end == argv[2] || *end || !std::isfinite(result.lod))
            return 2;
    }
    else if (tangents)
    {
        for (int i = 0; i < 3; ++i)
        {
            char* end;
            probe[i] = std::strtod(argv[2+i], &end);
            if (end == argv[2+i] || *end || !std::isfinite(probe[i]))
                return 2;
        }
        const double scale = std::max({std::abs(probe[0]), std::abs(probe[1]), std::abs(probe[2])});
        if (scale == 0)
            return 2;
        for (double& component : probe)
            component /= scale;
        const double magnitude = length(probe);
        for (double& component : probe)
            component /= magnitude;
    }
    else if (!sections && (argc != 2 || std::string_view(argv[1]) != "--mesh"))
    {
        std::fprintf(stderr, "pbr-assetc: expected --sections, --mesh, --tangents X Y Z or --textures LOD and core GLB on stdin\n");
        return 2;
    }
    Scene scene;
    Reads reads;
    Diagnostic error;
    Samples samples;
    TextureSet set;
    const bool ok = inspect(scene, reads, error, tangents, (textures || sections) ? &set : nullptr)
                 && (!tangents || sampleFrames(scene, samples, error))
                 && (!textures || inspectTextures(set, scene, result, error));
    if (sections)
    {
        if (ok && writeSections(scene, set, error))
            return 0;
        std::fprintf(stderr, "%s at %s: %s\n", error.code, error.at.c_str(), error.message);
        return 1;
    }
    std::printf(R"({"reads":{"indices":%zu,"attributes":%zu},)", reads.indices, reads.attributes);
    std::printf(R"("limits":{"depth":%zu,"entries":%zu,"elements":%zu,"vertices":%zu,"indices":%zu,)"
                R"("resource_bytes":%zu,"file_bytes":%zu,"sample_vertices":%zu,"sample_indices":%zu})",
                maxDepth, maxEntries, maxElements, maxElements, maxIndices, maxBufferBytes, maxJsonBytes,
                sampleVertices, sampleIndices);
    if (ok && textures)
        emitTextures(scene, set, result);
    else if (ok)
        emitScene(scene, samples, probe);
    else
        std::printf(R"(,"error":{"code":"%s","at":"%s","message":"%s"})", error.code, error.at.c_str(), error.message);
    std::puts("}");
    return ok ? 0 : 1;
}
