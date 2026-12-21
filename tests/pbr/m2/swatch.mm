// Native single-pixel swatches. The same public draw path renders every
// sample. Rows vary the material, columns vary the normal, frames vary light.
#include "../../../examples/pbr-common/metal_host.h"
#include "../../../examples/pbr-common/programs.h"
#include "../common/readback.h"
#include <array>
#include <vector>
#include <limits>

namespace
{
    using S = pbr::ValidationStatus;
    using Normal = std::array<float,3>;

    struct Request
    {
        uint32_t variant, mode, half, compensated;
        float view[3], light[3], lux[3], scale, sky[3];
    };
    static_assert(sizeof(Request) == 68);

    struct Probe
    {
        MetalHost& host;
        pbr::Context* ctx = nullptr;
        bgfx::ProgramHandle program = BGFX_INVALID_HANDLE;
        uint32_t variant = UINT32_MAX;
        pbr::SurfaceRef surface;
        pbr::MaterialRef rows[256];
        std::vector<float> coefficients;
        uint32_t w = 0, h = 0, frames = 0;

        explicit Probe(MetalHost& _host) : host(_host), coefficients(256*256*4) {}
        ~Probe()
        {
            if (ctx && pbr::destroy(ctx) != S::Ok)
                std::abort();
            if (bgfx::isValid(program))
                bgfx::destroy(program);
        }

        bool setup(FILE* inputs)
        {
            FILE* table = std::fopen("table.bin","rb");
            if (!table)
                return false;
            const bool valid = std::fread(coefficients.data(),sizeof(float),coefficients.size(),table)
                == coefficients.size() && std::fgetc(table) == EOF;
            std::fclose(table);
            uint32_t sizes[3];
            if (!valid || std::fread(sizes,sizeof(sizes),1,inputs) != 1)
                return false;
            w = sizes[0]; h = sizes[1]; frames = sizes[2];
            if (!w || !h || !frames || w > 16384 || h > 256 || w*h > 1048576 || frames > 4096
            ||  pbr::create(ctx,bgfx::getCaps()) != S::Ok)
                return false;
            std::vector<Normal> normals(w);
            if (std::fread(normals.data(),sizeof(Normal),w,inputs) != w)
                return false;
            std::vector<pbr::SurfaceVertex> vertices;
            vertices.reserve(w*h*6);
            for (unsigned y = 0; y < h; ++y)
                for (unsigned x = 0; x < w; ++x)
                {
                    const auto& n = normals[x];
                    const auto corner = [&](unsigned dx,unsigned dy)
                    {
                        vertices.push_back({{2.0f*(x+dx)/w-1.0f,1.0f-2.0f*(y+dy)/h,.5f},
                            {n[0],n[1],n[2]},{.5f,.5f}});
                    };
                    corner(0,1); corner(1,1); corner(1,0);
                    corner(1,0); corner(0,0); corner(0,1);
                }
            if (pbr::createSurface(*ctx,vertices.data(),uint32_t(vertices.size()),surface) != S::Ok)
                return false;

            pbr::TextureRef base, data;
            const uint8_t color[4] = {10,11,128,64}, channels[4] = {243,73,203,51};
            if (pbr::reserveTexture(*ctx,base) != S::Ok || pbr::reserveTexture(*ctx,data) != S::Ok
            ||  pbr::completeMaterialTexture(*ctx,base,pbr::MaterialMap::BaseColor,1,1,color,4) != S::Ok
            ||  pbr::completeMaterialTexture(*ctx,data,pbr::MaterialMap::MetallicRoughness,1,1,channels,4) != S::Ok)
                return false;
            for (unsigned y = 0; y < h; ++y)
            {
                float row[7];
                if (std::fread(row,sizeof(row),1,inputs) != 1)
                    return false;
                pbr::Material m;
                m.roughness = row[0];
                m.metallic = row[1];
                std::memcpy(m.baseColor,row+2,sizeof(m.baseColor));
                if (row[6] == 1)
                {
                    m.baseColorMap = base;
                    m.metallicRoughnessMap = data;
                }
                if (pbr::createMaterial(*ctx,m,rows[y]) != S::Ok)
                    return false;
            }
            return true;
        }

        bool controls(const MetalPrograms& programs)
        {
            // This control exercises the packaged library, including its FP flags.
            pbr::SurfaceVertex vertices[] = {{{0,0,0},{0,0,1},{0,0}},{{1,0,0},{0,0,1},{1,0}},
                                            {{0,1,0},{0,0,1},{0,1}}};
            unsigned count = 0;
            for (float z : {0.f,.01f,1.e-30f,2.f,std::numeric_limits<float>::infinity(),
                            std::numeric_limits<float>::quiet_NaN()})
            {
                vertices[0].normal[2] = z;
                pbr::SurfaceRef requested;
                if (pbr::createSurface(*ctx,vertices,3,requested) != S::InvalidResource || requested.epoch)
                    return false;
                ++count;
            }
            host.report[@"invalid_normals"] = @(count);
            // Check before createShader can register a conflicting binding.
            const auto conflict = bgfx::createUniform("u_pbrLight",bgfx::UniformType::Mat4);
            if (!bgfx::isValid(conflict))
                return false;
            const auto rejected = pbr::preflightLighting(*ctx);
            bgfx::UniformInfo info;
            bgfx::getUniformInfo(conflict,info);
            bgfx::destroy(conflict);
            const bool safe = rejected == S::MissingVariant && info.type == bgfx::UniformType::Mat4
                && info.num == 1 && pbr::preflightLighting(*ctx) == S::Ok;
            host.report[@"uniform_collision_rejected"] = @(safe);
            if (!safe)
                return false;
            const auto wrong = programs.create(@"textured");
            if (!bgfx::isValid(wrong))
                return false;
            const auto failure = pbr::configureLighting(*ctx,wrong,{coefficients.data(),uint32_t(coefficients.size()*4)});
            bgfx::destroy(wrong);
            host.report[@"wrong_program_rejected"] = @(failure == S::MissingVariant);
            const auto cube = programs.create(@"dimension-control");
            if (!bgfx::isValid(cube))
                return false;
            const auto dimension = pbr::configureLighting(*ctx,cube,{coefficients.data(),uint32_t(coefficients.size()*4)});
            bgfx::destroy(cube);
            host.report[@"wrong_dimension_rejected"] = @(dimension == S::MissingVariant);
            return failure == S::MissingVariant && dimension == S::MissingVariant;
        }

        bool measure(const Request& row, FILE* out, const MetalPrograms& programs, NSArray* names)
        {
            if (row.variant >= names.count || row.mode > uint32_t(pbr::LightingMode::EnvironmentSpecular)
            ||  row.half > 1 || row.compensated > 1)
                return false;
            if (variant != row.variant)
            {
                if (pbr::preflightLighting(*ctx) != S::Ok)
                    return false;
                auto next = programs.create(names[row.variant]);
                if (!bgfx::isValid(next))
                    return false;
                if (pbr::configureLighting(*ctx,next,{coefficients.data(),uint32_t(coefficients.size()*4)}) != S::Ok)
                {
                    bgfx::destroy(next);
                    return false;
                }
                if (bgfx::isValid(program))
                    bgfx::destroy(program);
                program = next;
                variant = row.variant;
            }
            pbr::Lighting frame;
            frame.orthographic = true;
            frame.mode = pbr::LightingMode(row.mode);
            std::memcpy(frame.eye,row.view,sizeof(row.view));
            std::memcpy(frame.toLight,row.light,sizeof(row.light));
            std::memcpy(frame.illuminance,row.lux,sizeof(row.lux));
            frame.storageScale = row.scale;
            frame.scattering = row.compensated ? pbr::Scattering::Compensated : pbr::Scattering::Single;
            std::memcpy(frame.uniformSky,row.sky,sizeof(row.sky));

            capture::Readback read;
            const auto format = row.half ? bgfx::TextureFormat::RGBA16F : bgfx::TextureFormat::RGBA32F;
            if (!read.allocate(uint16_t(w),uint16_t(h),format))
                return false;
            constexpr bgfx::ViewId views[] = {1,2};
            pbr::FramePlan plan{views,2,{w,h},{w,h}};
            pbr::FrameTargets targets;
            const auto status = row.half ? pbr::prepareFrame(*ctx,plan,targets)
                                         : pbr::prepareFloatFrame(*ctx,plan,targets);
            if (status != S::Ok)
                return false;
            bool ok = pbr::setLighting(*ctx,frame) == S::Ok;
            bgfx::setViewRect(1,0,0,uint16_t(w),uint16_t(h));
            bgfx::setViewFrameBuffer(1,targets.framebuffer);
            bgfx::setViewTransform(1,nullptr,nullptr);
            bgfx::setViewClear(1,BGFX_CLEAR_COLOR|BGFX_CLEAR_DEPTH,0x00000000,1.0f,0);
            bgfx::Encoder* encoder = bgfx::begin();
            for (unsigned y = 0; encoder && ok && y < h; ++y)
            {
                const pbr::LitDraw draw{surface,rows[y],6*w*y,6*w};
                ok = pbr::submitLit(*ctx,*encoder,draw) == S::Ok;
            }
            if (encoder)
                bgfx::end(encoder);
            if (pbr::finishFrame(*ctx) != S::Ok || !encoder || !ok || !read.queue(2,targets.color))
                return false;
            ok = host.frame();
            while (read.waiting(host.last))
                ok &= host.frame();
            const auto* data = read.take(host.last);
            auto* list = (NSMutableArray*)host.report[@"reads"];
            [list addObject:@[@(read.completion()),@(host.last),@(read.size()),@(targets.generation)]];
            return ok && data && std::fwrite(data,read.size(),1,out) == 1;
        }
    };

    bool run(MetalHost& host, const MetalPrograms& programs, NSArray* names)
    {
        host.report[@"reads"] = [NSMutableArray array];
        FILE* in = std::fopen("swatches.bin","rb");
        FILE* out = std::fopen("pixels.bin","wb");
        bool ok = in && out;
        if (ok)
        {
            Probe probe(host);
            ok = probe.setup(in) && probe.controls(programs);
            for (unsigned i = 0; ok && i < probe.frames; ++i)
            {
                Request item;
                ok = std::fread(&item,sizeof(item),1,in) == 1 && probe.measure(item,out,programs,names);
                if (!ok)
                    std::fprintf(stderr,"swatch %u failed\n",i);
            }
            ok &= std::fgetc(in) == EOF;
        }
        if (in)
            std::fclose(in);
        if (out)
            ok &= std::fclose(out) == 0;
        return ok;
    }
}

int main()
{
    @autoreleasepool
    {
        MetalHost host;
        MetalPrograms programs;
        NSArray* names = @[@"surface",@"linear",@"swapped",@"narrow",@"textured",@"dimension-control"];
        bool ok = host.identify() && programs.load(host.report,names)
            && host.open(@"Material measurements",false,NSMakeSize(256,128)) && host.drain();
        if (ok)
        {
            NSArray* before = host.counts();
            ok = run(host,programs,names);
            ok &= host.drain();
            host.report[@"before"] = before;
            host.report[@"after"] = host.counts();
            ok &= [before isEqual:host.report[@"after"]];
        }
        return host.close(ok) ? 0 : 1;
    }
}
