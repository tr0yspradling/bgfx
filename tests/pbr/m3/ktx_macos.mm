// Diagnostic for the typed KTX1 payloads staged by run_ktx_macos.py.
#include "../../../examples/pbr-common/metal_host.h"
#include "../../../examples/pbr-common/programs.h"
#include "../common/readback.h"
#include "../../../examples/pbr-common/environment_macos.h"

namespace
{
    struct Payload
    {
        NSString* name;
        uint16_t w,h;
        Format::Enum format;
        unsigned levels;
    };

    template<class H> struct Owned
    {
        H handle = BGFX_INVALID_HANDLE;
        ~Owned() { if (bgfx::isValid(handle)) bgfx::destroy(handle); }
    };

    struct Probe
    {
        MetalHost& host;
        Owned<bgfx::ProgramHandle> cube, plane;
        Owned<bgfx::UniformHandle> grid, cubeSampler, planeSampler;
        bgfx::VertexLayout layout;

        explicit Probe(MetalHost& h) : host(h) {}

        bool setup(const MetalPrograms& programs)
        {
            layout.begin().add(bgfx::Attrib::Position,3,bgfx::AttribType::Float)
                .add(bgfx::Attrib::TexCoord0,2,bgfx::AttribType::Float).end();
            cube.handle = programs.create(@"cube");
            plane.handle = programs.create(@"plane");
            grid.handle = bgfx::createUniform("u_grid",bgfx::UniformType::Vec4);
            cubeSampler.handle = bgfx::createUniform("s_cube",bgfx::UniformType::Sampler);
            planeSampler.handle = bgfx::createUniform("s_plane",bgfx::UniformType::Sampler);
            return bgfx::isValid(cube.handle) && bgfx::isValid(plane.handle) && bgfx::isValid(grid.handle)
                && bgfx::isValid(cubeSampler.handle) && bgfx::isValid(planeSampler.handle);
        }

        bool capture(bgfx::TextureHandle source, bool isCube, uint16_t w, uint16_t h,
                     float level, bool linear, FILE* out)
        {
            const uint16_t rows = isCube ? 6*h : h;
            capture::Readback read;
            if (!read.allocate(w,rows,Format::RGBA32F))
                return false;
            Owned<bgfx::FrameBufferHandle> target;
            target.handle = bgfx::createFrameBuffer(w,rows,Format::RGBA32F);
            if (!bgfx::isValid(target.handle))
                return false;
            const float u = isCube ? w : 1, v = isCube ? rows : 1;
            const float triangle[][5] = {{-1,1,0,0,0},{3,1,0,2*u,0},{-1,-3,0,0,2*v}};
            Owned<bgfx::VertexBufferHandle> vb;
            vb.handle = bgfx::createVertexBuffer(bgfx::copy(triangle,sizeof(triangle)),layout);
            if (!bgfx::isValid(vb.handle))
                return false;
            bgfx::setViewRect(1,0,0,w,rows);
            bgfx::setViewFrameBuffer(1,target.handle);
            bgfx::setVertexBuffer(0,vb.handle);
            bgfx::setState(BGFX_STATE_WRITE_RGB | BGFX_STATE_WRITE_A);
            if (isCube)
            {
                const float data[] = {float(w),float(h),level,float(linear)};
                bgfx::setUniform(grid.handle,data);
            }
            bgfx::setTexture(0,isCube ? cubeSampler.handle : planeSampler.handle,source,
                             BGFX_SAMPLER_UVW_CLAMP | (linear ? 0 : BGFX_SAMPLER_POINT));
            bgfx::submit(1,isCube ? cube.handle : plane.handle);
            if (!read.queue(2,bgfx::getTexture(target.handle)))
                return false;
            bool ok = host.frame();
            while (read.waiting(host.last))
                ok &= host.frame();
            const auto* data = read.take(host.last);
            [host.report[@"reads"] addObject:@[@(read.completion()),@(host.last),@(read.size()),@(level),@(linear)]];
            return ok && data && std::fwrite(data,read.size(),1,out)==1;
        }

        bool sample(const Payload& p)
        {
            const bool isCube = p.format == Format::RGBA16F;
            NSData* data = [NSData dataWithContentsOfFile:[p.name stringByAppendingString:@".ktx"]];
            if (!data || data.length > UINT32_MAX || !bgfx::isTextureValid(0,isCube,1,p.format,0))
                return false;
            bgfx::TextureInfo info{};
            Owned<bgfx::TextureHandle> texture;
            texture.handle = bgfx::createTexture(bgfx::copy(data.bytes,uint32_t(data.length)),0,0,&info);
            if (!bgfx::isValid(texture.handle) || info.width!=p.w || info.height!=p.h
                || info.format!=p.format || info.cubeMap!=isCube || info.numLayers!=1)
                return false;
            // createTexture estimates the full chain from hasMips. Check usable levels by sampling.
            host.report[@"reported_mips"][p.name] = @(info.numMips);
            return record(p,texture.handle,@".rgba");
        }

        bool record(const Payload& p, bgfx::TextureHandle texture, NSString* suffix)
        {
            const bool isCube = p.format == Format::RGBA16F;
            FILE* out = std::fopen([p.name stringByAppendingString:suffix].fileSystemRepresentation,"wb");
            if (!out)
                return false;
            bool ok = true;
            for (unsigned i=0; ok && i<p.levels; ++i)
                ok = capture(texture,isCube,p.w>>i,p.h>>i,float(i),false,out);
            for (unsigned i=0; ok && i+1<p.levels; ++i)
                ok = capture(texture,true,5,1,float(i)+.5f,true,out);
            if (ok && p.levels==7)
                ok = capture(texture,true,4,4,8,false,out);
            return std::fclose(out)==0 && ok;
        }
    };

    using Status = pbr::ValidationStatus;

    bool transaction(Probe& probe, const Payload* all, pbr::Context& ctx, const EnvironmentFiles& files)
    {
        NSMutableArray* events = [NSMutableArray array];
        probe.host.report[@"transaction"] = events;
        const auto package = files.package();
        pbr::EnvironmentRef ref{};
        pbr::EnvironmentInfo before{}, after{};
        const auto inspect = [&](pbr::EnvironmentInfo& info)
        {
            if (pbr::inspectEnvironment(ctx,ref,info)!=Status::Ok
                || std::memcmp(info.identity.key,files.identity.key,32)
                || std::memcmp(info.identity.indexSha256,files.identity.indexSha256,32))
                return false;
            for (const auto handle : info.textures)
                if (!bgfx::isValid(handle))
                    return false;
            return true;
        };
        if (pbr::validateEnvironment(package,files.identity)!=Status::Ok
            || pbr::replaceEnvironment(ctx,package,files.identity,ref)!=Status::Ok || !inspect(before))
            return false;
        [events addObject:@"initial"];
        const auto original = ref;
        const auto reject = [&](const pbr::EnvironmentPackage& bad, const pbr::EnvironmentIdentity& expected)
        {
            if (pbr::replaceEnvironment(ctx,bad,expected,ref)!=Status::InvalidResource
                || ref.epoch!=original.epoch || ref.generation!=original.generation || ref.slot!=original.slot
                || !inspect(after))
                return false;
            for (unsigned i=0; i<5; ++i)
                if (before.textures[i].idx!=after.textures[i].idx)
                    return false;
            return true;
        };
        auto broken = package;
        const auto& diffuse = package.textures[1];
        std::vector<uint8_t> bytes(diffuse.data,diffuse.data+diffuse.size);
        bytes[68] ^= 1;
        broken.textures[1].data = bytes.data();
        if (!reject(broken,files.identity))
            return false;
        [events addObject:@"payload"];
        auto wrong = files.identity;
        wrong.key[0] ^= 1;
        if (!reject(package,wrong))
            return false;
        [events addObject:@"key"];
        wrong = files.identity;
        wrong.indexSha256[0] ^= 1;
        if (!reject(package,wrong))
            return false;
        [events addObject:@"index"];
        const auto sampleAll = [&](NSString* suffix)
        {
            constexpr unsigned slots[] = {2,0,1,3,4}; // Capture order begins with the partial chain.
            for (unsigned i=0; i<5; ++i)
                if (!probe.record(all[i],after.textures[slots[i]],suffix))
                    return false;
            return true;
        };
        if (!sampleAll(@".prior.rgba"))
            return false;
        [events addObject:@"preserved"];
        NSArray* priorReads = [probe.host.report[@"reads"] copy];
        probe.host.report[@"prior_reads"] = priorReads;
        probe.host.report[@"reads"] = [NSMutableArray array];
        if (pbr::replaceEnvironment(ctx,package,files.identity,ref)!=Status::Ok
            || pbr::inspectEnvironment(ctx,original,before)!=Status::StaleHandle
            || !inspect(after) || !sampleAll(@".rgba"))
            return false;
        [events addObject:@"reloaded"];
        if (pbr::destroyEnvironment(ctx,ref)!=Status::Ok
            || pbr::inspectEnvironment(ctx,ref,after)!=Status::StaleHandle)
            return false;
        [events addObject:@"retired"];
        return true;
    }

    bool run(MetalHost& host, const MetalPrograms& programs, const EnvironmentFiles* files)
    {
        Probe probe(host);
        host.report[@"reads"] = [NSMutableArray array];
        host.report[@"reported_mips"] = [NSMutableDictionary dictionary];
        if (!probe.setup(programs))
            return false;
        const Payload all[] = {
            {@"specular",256,256,Format::RGBA16F,7}, {@"source",512,512,Format::RGBA16F,10},
            {@"diffuse",32,32,Format::RGBA16F,1}, {@"basis",256,256,Format::RGBA32F,1},
            {@"compact",512,128,Format::R32F,1}
        };
        if (files)
        {
            pbr::Context* context = nullptr;
            if (pbr::create(context,bgfx::getCaps())!=Status::Ok)
                return false;
            const bool ok = transaction(probe,all,*context,*files);
            return pbr::destroy(context)==Status::Ok && ok;
        }
        for (const auto& payload : all)
            if (!probe.sample(payload))
                return false;
        return true;
    }
}

int main(int argc, char** argv)
{
    @autoreleasepool
    {
        EnvironmentFiles files;
        if (argc!=1 && (argc!=3 || !files.load(".",argv[1],argv[2])))
            return 1;
        MetalHost host;
        MetalPrograms programs;
        bool ok = host.identify() && programs.load(host.report,@[@"cube",@"plane"])
            && host.open(@"KTX samples",false,NSMakeSize(256,128)) && host.drain();
        if (ok)
        {
            host.report[@"before"] = host.counts();
            ok = run(host,programs,argc==3 ? &files : nullptr);
            ok &= host.drain();
            host.report[@"after"] = host.counts();
            ok &= [host.report[@"before"] isEqual:host.report[@"after"]];
        }
        return host.close(ok) ? 0 : 1;
    }
}
