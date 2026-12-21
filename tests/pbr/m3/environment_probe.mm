// Immutable environment selection per frame. Every material row shares
// the same sequence of world normals and the same orthographic camera.
#include <bgfx/pbr.h>
#include "../../../examples/pbr-common/environment_macos.h"
#include "../../../examples/pbr-common/metal_host.h"
#include "../../../examples/pbr-common/programs.h"
#include "../common/readback.h"
#include <array>
#include <vector>
#include <cstddef>

namespace
{
    using S = pbr::ValidationStatus;
    using Normal = std::array<float,3>;

    struct Request
    {
        uint32_t sky, mode, compensated;
        float view[3], light[3], lux[3], scale, rotation[4], intensity;
    };
    static_assert(sizeof(Normal) == 12 && sizeof(Request) == 72);
    static_assert(offsetof(Request,view) == 12 && offsetof(Request,rotation) == 52);

    struct Probe
    {
        MetalHost& host;
        pbr::Context* ctx = nullptr;
        bgfx::ProgramHandle program = BGFX_INVALID_HANDLE;
        pbr::EnvironmentRef skies[8]{};
        uint32_t count = 0;
        pbr::SurfaceRef surface;
        pbr::MaterialRef rows[256];
        uint32_t w = 0, h = 0, frames = 0;
        bool rolled = false, tiny = false;

        explicit Probe(MetalHost& _host) : host(_host) {}
        ~Probe()
        {
            if (ctx && pbr::destroy(ctx) != S::Ok)
                std::abort();
            if (bgfx::isValid(program))
                bgfx::destroy(program);
        }

        bool setup(FILE* inputs, const MetalPrograms& programs, int argc, char** argv)
        {
            if (argc < 4 || argc > 25 || (argc-1)%3)
                return false;
            uint32_t sizes[3];
            if (std::fread(sizes,sizeof(sizes),1,inputs) != 1)
                return false;
            const bool cancellation = (sizes[0] & 0x80000000) != 0;
            rolled = (sizes[0] & 0x40000000) != 0;
            tiny = (sizes[0] & 0x20000000) != 0;
            if (tiny && rolled)
                return false;
            const float scale = tiny ? 1.0e-8f : 1.f;
            w = sizes[0] & 0x1fffffff; h = sizes[1]; frames = sizes[2];
            if ((cancellation && w != 2) || !w || !h || !frames || w > 16384 || h > 256 || w*h > 1048576 || frames > 4096
            ||  pbr::create(ctx,bgfx::getCaps()) != S::Ok)
                return false;
            for (int i=1; i<argc; i+=3)
            {
                EnvironmentFiles files;
                if (!files.load(argv[i],argv[i+1],argv[i+2])
                ||  pbr::replaceEnvironment(*ctx,files.package(),files.identity,skies[count]) != S::Ok)
                    return false;
                ++count;
            }
            host.report[@"sky_count"] = @(count);
            if (pbr::preflightEnvironmentLighting(*ctx) != S::Ok)
                return false;
            program = programs.create(@"environment");
            if (!bgfx::isValid(program) || pbr::configureEnvironmentLighting(*ctx,program) != S::Ok)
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
                        const float sign = cancellation && x == 1 && dx ? -1.f : 1.f;
                        vertices.push_back({{(2.0f*(x+dx)/w-1.0f)*scale,(1.0f-2.0f*(y+dy)/h)*scale,.5f*scale},
                            {sign*n[0],sign*n[1],sign*n[2]},{.5f,.5f}});
                    };
                    corner(0,1); corner(1,1); corner(1,0);
                    corner(1,0); corner(0,0); corner(0,1);
                }
            if (pbr::createSurface(*ctx,vertices.data(),uint32_t(vertices.size()),surface) != S::Ok)
                return false;

            for (unsigned y = 0; y < h; ++y)
            {
                float row[5];
                if (std::fread(row,sizeof(row),1,inputs) != 1)
                    return false;
                pbr::Material m;
                m.roughness = row[0];
                m.metallic = row[1];
                std::memcpy(m.baseColor,row+2,3*sizeof(float));
                if (pbr::createMaterial(*ctx,m,rows[y]) != S::Ok)
                    return false;
            }
            return true;
        }

        bool measure(const Request& row, FILE* out)
        {
            if (row.sky >= count || row.mode > uint32_t(pbr::LightingMode::SpecularTotal)
            ||  row.compensated > 1)
                return false;
            pbr::Lighting frame;
            frame.orthographic = true;
            frame.mode = static_cast<pbr::LightingMode>(row.mode);
            std::memcpy(frame.eye,row.view,sizeof(row.view));
            std::memcpy(frame.toLight,row.light,sizeof(row.light));
            std::memcpy(frame.illuminance,row.lux,sizeof(row.lux));
            frame.storageScale = row.scale;
            frame.scattering = row.compensated ? pbr::Scattering::Compensated : pbr::Scattering::Single;
            frame.environment.handle = skies[row.sky];
            frame.environment.intensity = row.intensity;
            std::memcpy(frame.environment.rotation,row.rotation,sizeof(row.rotation));

            capture::Readback read;
            if (!read.allocate(uint16_t(w),uint16_t(h),bgfx::TextureFormat::RGBA32F))
                return false;
            constexpr bgfx::ViewId views[] = {1,2};
            pbr::FramePlan plan{views,2,{w,h},{w,h}};
            pbr::FrameTargets targets;
            if (pbr::prepareFloatFrame(*ctx,plan,targets) != S::Ok)
                return false;
            bool ok = pbr::setLighting(*ctx,frame) == S::Ok;
            bgfx::setViewRect(1,0,0,uint16_t(w),uint16_t(h));
            bgfx::setViewFrameBuffer(1,targets.framebuffer);
            // A +90 degree roll of the observer changes the view basis
            // sampled by the shader. Undo the roll in projection to keep
            // the one-pixel measurement grid fixed in clip coordinates.
            const float view[] = {0,-1,0,0, 1,0,0,0, 0,0,1,0, 0,0,0,1};
            const float projection[] = {0,1,0,0, -1,0,0,0, 0,0,1,0, 0,0,0,1};
            const float zoom[] = {1.e8f,0,0,0, 0,1.e8f,0,0, 0,0,1.e8f,0, 0,0,0,1};
            bgfx::setViewTransform(1,rolled ? view : nullptr,rolled ? projection : tiny ? zoom : nullptr);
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

    bool run(MetalHost& host, const MetalPrograms& programs, int argc, char** argv)
    {
        host.report[@"reads"] = [NSMutableArray array];
        FILE* in = std::fopen("swatches.bin","rb");
        FILE* out = std::fopen("pixels.bin","wb");
        bool ok = in && out;
        if (ok)
        {
            Probe probe(host);
            ok = probe.setup(in,programs,argc,argv);
            for (unsigned i = 0; ok && i < probe.frames; ++i)
            {
                Request item;
                ok = std::fread(&item,sizeof(item),1,in) == 1 && probe.measure(item,out);
                if (!ok)
                    std::fprintf(stderr,"swatch %u failed\n",i);
            }
            ok &= std::fgetc(in) == EOF && !std::ferror(in);
        }
        if (in)
            std::fclose(in);
        if (out)
            ok &= std::fclose(out) == 0;
        return ok;
    }
}

int main(int argc, char** argv)
{
    @autoreleasepool
    {
        MetalHost host;
        MetalPrograms programs;
        bool ok = host.identify() && programs.load(host.report,@[@"environment"])
            && host.open(@"Environment measurements",false,NSMakeSize(256,128)) && host.drain();
        if (ok)
        {
            NSArray* before = host.counts();
            ok = run(host,programs,argc,argv);
            ok &= host.drain();
            host.report[@"before"] = before;
            host.report[@"after"] = host.counts();
            ok &= before.count == 11 && [before isEqual:host.report[@"after"]];
        }
        return host.close(ok) ? 0 : 1;
    }
}
