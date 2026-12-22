// Native Metal smoke test for texture_cases.triangle("painted.glb").
#include "../../../examples/pbr-common/metal_host.h"

namespace
{
    using namespace pbr;
    using S = ValidationStatus;

    // Three linear RGBA32F chains (2x2, 1x1) end the fixture.
    constexpr uint32_t pixelBytes = 3 * (4 + 1) * 16;

    bool painted(const AssetInfo& a)
    {
        if (!bgfx::isValid(a.vertices) || !bgfx::isValid(a.indices)
            || a.scene || a.vertexCount != 3 || a.indexCount != 3 || a.primitiveCount != 1
            || a.instanceCount != 2 || a.textureCount != 3 || a.materialCount != 1
            || !a.instances || !a.primitives || !a.textures || !a.materials)
            return false;
        const auto& p = a.primitives[0];
        const auto& m = a.materials[0];
        using P = AssetPrimitive;
        constexpr unsigned flags = P::Tangent | P::UV0 | P::UV1 | P::Color | P::DoubleSided;
        if (p.material || p.flags != flags || p.vertexCount != 3 || p.indexCount != 3
            || !m.masked || m.metallic != .25f || m.roughness != .5f
            || a.bounds.minimum[0] != -1 || a.bounds.maximum[0] != 1)
            return false;
        constexpr unsigned bindings[] = {0, 1, 1, 2, 0};
        constexpr unsigned uv[] = {0, 0, 0, 1, 1};
        for (unsigned i = 0; i < AssetMaterial::Count; ++i)
        {
            const auto& map = m.maps[i];
            if (map.texture != bindings[i] || map.uv != uv[i]
                || map.wrapS != 33071 || map.wrapT != 33071 || map.magFilter != 9728 || map.minFilter != 9728)
                return false;
        }
        for (unsigned i = 0; i < 2; ++i)
        {
            const auto& instance = a.instances[i];
            if (instance.node != i || instance.mesh || instance.firstPrimitive || instance.primitiveCount != 1
                || instance.parity != (i ? -1 : 1))
                return false;
            for (unsigned j = 0; j < 16; ++j)
                if (instance.world[j] != (j == 0 ? instance.parity : int(j % 5 == 0)))
                    return false;
        }
        for (unsigned i = 0; i < 3; ++i)
        {
            const auto& t = a.textures[i];
            if (!bgfx::isValid(t.handle) || unsigned(t.role) != i
                || t.width != 2 || t.height != 2 || t.levels != 2)
                return false;
        }
        return true;
    }

    // The caller keeps storage live through shutdown, even on device failure.
    bool readMips(MetalHost& host, const AssetInfo& a, const uint8_t* expected, uint8_t* storage)
    {
        constexpr uint64_t flags = BGFX_TEXTURE_BLIT_DST | BGFX_TEXTURE_READ_BACK;
        if (!bgfx::isTextureValid(0, false, 1, Format::RGBA32F, flags))
            return false;
        NSMutableArray* reads = [NSMutableArray array];
        host.report[@"readbacks"] = reads;
        for (unsigned i = 0; i < a.textureCount; ++i)
        for (uint8_t mip = 0; mip < a.textures[i].levels; ++mip)
        {
            const uint16_t side = 2 >> mip;
            const uint32_t size = side * side * 16;
            bgfx::TextureRegion dst, src;
            dst.init(bgfx::createTexture2D(side, side, false, 1, Format::RGBA32F, flags), 0, 0, side, side);
            if (!bgfx::isValid(dst.handle))
                return false;
            src.init(a.textures[i].handle, 0, 0, side, side);
            src.mip = mip;
            std::memset(storage, 0xff, size);
            bgfx::blit(1, dst, src);
            const uint32_t ready = bgfx::read(dst, storage);
            unsigned frames = 0;
            do
            {
                if (++frames > 16 || !host.frame())
                {
                    bgfx::destroy(dst.handle);
                    return false;
                }
            } while (host.last - ready >= 0x80000000u);
            bgfx::destroy(dst.handle);
            const bool matched = std::memcmp(storage, expected, size) == 0;
            [reads addObject:@{@"texture": @(i), @"mip": @(mip), @"ready": @(ready),
                               @"completed": @(host.last), @"bytes": @(size), @"matched": @(matched)}];
            if (!matched)
                return false;
            expected += size;
        }
        return host.drain();
    }

    bool exercise(MetalHost& host, Context& ctx, PackageBytes package, uint8_t* storage)
    {
        Report r = host.report;
        AssetRef ref{};
        AssetInfo a{};
        if (loadAsset(ctx, package, ref) != S::Ok || !host.drain()
            || inspectAsset(ctx, ref, a) != S::Ok || !painted(a))
            return false;
        NSArray* loaded = MetalHost::counts();
        r[@"loaded"] = loaded;
        r[@"metadata"] = @{@"vertices": @(a.vertexCount), @"indices": @(a.indexCount),
            @"primitives": @(a.primitiveCount), @"materials": @(a.materialCount),
            @"instances": @(a.instanceCount), @"parity": @[@(a.instances[0].parity), @(a.instances[1].parity)],
            @"textures": @(a.textureCount), @"masked": @(a.materials[0].masked),
            @"metallic": @(a.materials[0].metallic), @"roughness": @(a.materials[0].roughness),
            @"roles": @[@(int(a.textures[0].role)), @(int(a.textures[1].role)), @(int(a.textures[2].role))]};
        if (!readMips(host, a, package.data + package.size - pixelBytes, storage)
            || ![loaded isEqual:MetalHost::counts()] || destroyAsset(ctx, ref) != S::Ok || !host.drain())
            return false;
        r[@"released"] = MetalHost::counts();
        return [r[@"released"] isEqual:r[@"before"]];
    }
}

int main()
{
    @autoreleasepool
    {
        MetalHost host;
        NSData* file = [NSData dataWithContentsOfFile:@"scene.bin"];
        if (file.length < pixelBytes || file.length > UINT32_MAX || !host.identify()
            || !host.open(@"Prepared scene", false, NSMakeSize(320, 240)) || !host.drain())
        {
            host.close(false);
            return 1;
        }
        const pbr::PackageBytes package{static_cast<const uint8_t*>(file.bytes), uint32_t(file.length)};
        host.report[@"before"] = MetalHost::counts();
        pbr::Context* ctx = nullptr;
        alignas(16) uint8_t storage[64];
        bool ok = pbr::create(ctx, bgfx::getCaps()) == S::Ok && ctx && exercise(host, *ctx, package, storage);
        if (ctx)
            ok &= pbr::destroy(ctx) == S::Ok && !ctx;
        ok &= host.drain();
        host.report[@"after"] = MetalHost::counts();
        ok &= [host.report[@"before"] isEqual:host.report[@"after"]];
        return host.close(ok) ? 0 : 1;
    }
}
