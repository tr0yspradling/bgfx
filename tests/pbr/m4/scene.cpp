// ASSET-01. Compare the bytes queued for bgfx with the prepared triangle.
#include "../m1/mock_device.h"
#include <fstream>
#include <iterator>
#include <vector>

namespace
{
    using namespace bgfx;
    using namespace bgfx::pbr;
    const uint8_t* expected;

    void observe(const void* data, uint32_t size)
    {
        constexpr uint32_t lengths[] = {216, 12, 64, 16, 64, 16, 64, 16};
        CHECK(copies < 8 && size == lengths[copies]);
        CHECK(std::memcmp(data, expected, size) == 0);
        expected += size;
        if (copies == 1) // Skip the primitive, two instances, material, three views and six mips.
            expected += 56 + 2*80 + 172 + 3*24 + 6*16;
    }
}

int main(int argc, char** argv)
{
    CHECK(argc == 2);
    Caps caps{};
    caps.rendererType = RendererType::Metal;
    caps.supported = BGFX_CAPS_INDEX32;
    caps.limits.maxViews = 32;
    caps.limits.maxVertexBuffers = caps.limits.maxIndexBuffers = caps.limits.maxTextures = 16;
    caps.limits.maxVertexLayouts = caps.limits.maxVertexAttributes = caps.limits.maxTextureSamplers = 16;
    caps.limits.maxVertexStreams = caps.limits.maxTextureLayers = 1;
    caps.limits.maxTextureSize = 8192;
    caps.limits.maxFBAttachments = 8;
    caps.formats[TextureFormat::RGBA16F] = BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER | BGFX_CAPS_FORMAT_TEXTURE_2D;
    caps.formats[TextureFormat::D24S8] = BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER;
    caps.formats[TextureFormat::RGBA32F] = BGFX_CAPS_FORMAT_TEXTURE_2D;
    deviceCaps = &caps;
    traceUploads = true;
    observeCopy = observe;
    Context* ctx = nullptr;
    CHECK(create(ctx, deviceCaps) == ValidationStatus::Ok);
    AssetRef ref{};
    {
        std::ifstream file(argv[1], std::ios::binary);
        const std::vector<uint8_t> bytes(std::istreambuf_iterator<char>{file}, {});
        CHECK(bytes.size() == 576 + 216 + 12 + 56 + 160 + 172 + 72 + 96 + 240);
        expected = bytes.data() + 576;
        CHECK(loadAsset(*ctx, {bytes.data(), uint32_t(bytes.size())}, ref) == ValidationStatus::Ok);
        CHECK(expected == bytes.data()+bytes.size() && copies == 8 && !pendingCopy);
    }
    AssetInfo info;
    CHECK(inspectAsset(*ctx, ref, info) == ValidationStatus::Ok);
    CHECK(buffers == 1 && indices == 1 && textures == 3 && updates == 6);
    CHECK(info.instanceCount == 2 && info.instances[1].parity == -1);
    CHECK(info.materialCount == 1 && info.materials[0].metallic == .25f);
    CHECK(destroyAsset(*ctx, ref) == ValidationStatus::Ok);
    CHECK(!ref.epoch && !ref.generation && ref.slot == UINT16_MAX);
    CHECK(!buffers && !indices && !textures);
    CHECK(destroy(ctx) == ValidationStatus::Ok && !ctx);
    std::printf("{\"copies\":%u,\"mips\":%u}\n", copies, updates);
}
