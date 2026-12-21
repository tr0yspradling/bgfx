// Private inspection stage. The source-profile reader supplies a single bounded,
// self-contained GLB on stdin. No file or URI resolution happens in this process.
#define CGLTF_IMPLEMENTATION
#include "mesh.h"
#include <cstdio>
#include <cstring>
#include <string_view>

namespace
{
    using namespace pbr_assetc;

    bool inspect(Scene& scene, Reads& reads, Diagnostic& error)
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
        const bool ok = process(*source, scene, reads, error);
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

    void primitive(const Primitive& p)
    {
        const size_t count = p.attributes.front().values.size();
        std::printf(R"({"material":%zu,"vertex_count":%zu,"index_count":%zu,"bounds":)",
                    p.material, count, p.indices.size());
        bounds(p.bounds);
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

    void emitScene(const Scene& scene)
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
            array(mesh.primitives.size(), [&](size_t j) { primitive(mesh.primitives[j]); });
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
            for (const auto& attr : scene.meshes[item.mesh].primitives.front().attributes)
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
    if (argc != 2 || std::string_view(argv[1]) != "--mesh")
    {
        std::fprintf(stderr, "pbr-assetc: expected --mesh and source-profile GLB on stdin\n");
        return 2;
    }
    Scene scene;
    Reads reads;
    Diagnostic error;
    const bool ok = inspect(scene, reads, error);
    std::printf(R"({"reads":{"indices":%zu,"attributes":%zu},)", reads.indices, reads.attributes);
    std::printf(R"("limits":{"depth":%zu,"entries":%zu,"elements":%zu,"vertices":%zu,"indices":%zu,)"
                R"("resource_bytes":%zu,"file_bytes":%zu,"sample_vertices":%zu,"sample_indices":%zu})",
                maxDepth, maxEntries, maxElements, maxElements, maxIndices, maxBufferBytes, maxJsonBytes,
                sampleVertices, sampleIndices);
    if (ok)
        emitScene(scene);
    else
        std::printf(R"(,"error":{"code":"%s","at":"%s","message":"%s"})", error.code, error.at.c_str(), error.message);
    std::puts("}");
    return ok ? 0 : 1;
}
