// LIGHT-01. One pixel gives a binary-exact interpolation midpoint. On a
// three-pixel grid the origin can miss the center by a fraction of a micron.
#include "../../../examples/pbr-common/metal_host.h"
#include "../../../examples/pbr-common/programs.h"
#include "../../../examples/pbr-common/environment_macos.h"
#include "../common/readback.h"

namespace
{
    using namespace pbr;
    using S = ValidationStatus;
    using Type = PunctualLight::Type;

    // Independent world-space controls. The importer receives a node hierarchy.
    constexpr PunctualLight controls[] = {
        {Type::Directional, {}, {0,0,-1}, {1,1,1}, 40},
        {Type::Point, {}, {0,0,-1}, {1,1,1}, 100},
        {Type::Spot, {}, {0,0,-1}, {1,1,1}, 100, 0, .643501109f, .927295218f},
        {Type::Point, {}, {0,0,-1}, {1,.5f,.25f}, 64, 4},
        {Type::Spot, {3,0,4}, {-.6f,0,-.8f}, {.5f,.25f,1}, 250, 10, .02f, .05f},
        {}, {}, {}, {}
    };
    constexpr unsigned capacity = sizeof(controls)/sizeof(controls[0]);
    static_assert(capacity == 1+kMaxLocalLights);

    struct Probe
    {
        uint32_t first, count, mode, pipeline;
        float position[3], normal[3];
    };
    static_assert(sizeof(Probe) == 40);

    struct Study
    {
        MetalHost& host;
        Context* ctx = nullptr;
        EnvironmentRef sky{};
        AssetRef assets[2]{};
        AssetInfo scenes[2]{};
        bgfx::ProgramHandle program = BGFX_INVALID_HANDLE;
        MaterialRef material{};
        SurfaceRef plane{};

        explicit Study(MetalHost& _host) : host(_host) {}
        ~Study()
        {
            if (ctx && destroy(ctx) != S::Ok)
                std::abort();
            if (bgfx::isValid(program))
                bgfx::destroy(program);
        }

        bool setup(const Probe* probes, unsigned size, char** argv)
        {
            EnvironmentFiles files;
            if (create(ctx,bgfx::getCaps()) != S::Ok || !files.load("studio",argv[1],argv[2])
            ||  replaceEnvironment(*ctx,files.package(),files.identity,sky) != S::Ok)
                return false;
            for (unsigned i = 0; i < 2; ++i)
            {
                NSData* bytes = [NSData dataWithContentsOfFile:i ? @"glb.bin" : @"gltf.bin"];
                if (!bytes.length || bytes.length > UINT32_MAX
                ||  loadAsset(*ctx,{static_cast<const uint8_t*>(bytes.bytes),uint32_t(bytes.length)},assets[i]) != S::Ok
                ||  inspectAsset(*ctx,assets[i],scenes[i]) != S::Ok
                ||  scenes[i].lightCount != capacity || !scenes[i].lights)
                    return false;
            }
            // Reject a scalar under the array's name before shader creation can resize it.
            auto collision = bgfx::createUniform("u_pbrLocal",bgfx::UniformType::Vec4);
            if (!bgfx::isValid(collision))
                return false;
            const bool rejected = preflightLighting(*ctx,LightVariant::Punctual) == S::MissingVariant;
            bgfx::destroy(collision);
            host.report[@"collision_rejected"] = @(rejected);
            std::vector<SurfaceVertex> vertices;
            for (unsigned i = 0; i < size; ++i)
            {
                const float* n = probes[i].normal;
                for (auto p : {SurfaceVertex{{-1,-1,0},{n[0],n[1],n[2]},{}},
                               SurfaceVertex{{ 3,-1,0},{n[0],n[1],n[2]},{}},
                               SurfaceVertex{{-1, 3,0},{n[0],n[1],n[2]},{}}})
                    vertices.push_back(p);
            }
            const Material m{{.6f,.3f,.4f,1},.4f,.55f};
            return rejected && host.drain() && createMaterial(*ctx,m,material) == S::Ok
                && createSurface(*ctx,vertices.data(),uint32_t(vertices.size()),plane) == S::Ok;
        }

        bool configure(unsigned pipeline, const MetalPrograms& programs, const ReflectanceBasis& table)
        {
            const bool environment = pipeline & 1;
            const auto variant = pipeline < 2 ? LightVariant::Punctual : LightVariant::Directional;
            if ((environment ? preflightEnvironmentLighting(*ctx,variant) : preflightLighting(*ctx,variant)) != S::Ok)
                return false;
            NSArray* names = @[@"punctual",@"punctual-environment",@"surface",@"environment"];
            auto next = programs.create(names[pipeline]);
            if (!bgfx::isValid(next))
                return false;
            const auto status = environment ? configureEnvironmentLighting(*ctx,next,variant)
                                            : configureLighting(*ctx,next,table,variant);
            if (status != S::Ok)
            {
                bgfx::destroy(next);
                return false;
            }
            if (bgfx::isValid(program))
                bgfx::destroy(program);
            program = next;
            return true;
        }

        bool measure(const Probe& p, unsigned index, const PunctualLight* lights, FILE* out)
        {
            constexpr bgfx::ViewId views[] = {1,2};
            FramePlan plan{views,2,{1,1},{1,1}};
            FrameTargets target;
            capture::Readback read;
            if (!read.allocate(1,1,Format::RGBA32F) || prepareFloatFrame(*ctx,plan,target) != S::Ok)
                return false;
            Lighting frame;
            frame.mode = LightingMode(p.mode);
            frame.orthographic = true;
            frame.scattering = Scattering::Compensated;
            if (p.pipeline & 1)
                frame.environment.handle = sky;
            if (p.pipeline >= 2)
                for (unsigned j = 0; j < 3; ++j)
                {
                    frame.illuminance[j] = lights[0].intensity * lights[0].color[j];
                    frame.toLight[j] = -lights[0].direction[j];
                }
            bool ok = true;
            if (!index && lights == controls)
            {
                // The nine-entry list fits only with a sun. Eight locals plus a
                // repeated ninth local must fail before the valid frame is set.
                PunctualLight overflow[capacity]{};
                ok = setLighting(*ctx,frame,overflow,capacity) == S::LightLimit;
                overflow[0].type = overflow[1].type = Type::Directional;
                ok &= setLighting(*ctx,frame,overflow,2) == S::LightLimit;
                host.report[@"overflow_rejected"] = @(ok);
            }
            ok &= (p.pipeline >= 2 ? setLighting(*ctx,frame)
                                   : setLighting(*ctx,frame,lights+p.first,p.count)) == S::Ok;
            LitDraw draw{plane,material,3*index,3};
            const float* x = p.position;
            std::memcpy(draw.model+12,x,3*sizeof(float));
            const float view[] = {1,0,0,0, 0,1,0,0, 0,0,1,0, -x[0],-x[1],.5f-x[2],1};
            bgfx::setViewTransform(1,view,nullptr);
            bgfx::setViewRect(1,0,0,1,1);
            bgfx::setViewFrameBuffer(1,target.framebuffer);
            bgfx::setViewClear(1,BGFX_CLEAR_COLOR|BGFX_CLEAR_DEPTH,0u,1.0f,0);
            auto* encoder = bgfx::begin();
            if (encoder)
            {
                ok = ok && submitLit(*ctx,*encoder,draw) == S::Ok;
                bgfx::end(encoder);
            }
            if (finishFrame(*ctx) != S::Ok || !ok || !encoder || !read.queue(2,target.color))
                return false;
            ok = host.frame();
            while (read.waiting(host.last))
                ok &= host.frame();
            const void* pixels = read.take(host.last);
            [host.report[@"reads"] addObject:@[@(read.completion()),@(host.last),@(read.size()),@(target.generation)]];
            return ok && pixels && std::fwrite(pixels,read.size(),1,out) == 1;
        }
    };

    bool run(MetalHost& host, const MetalPrograms& programs, char** argv, FILE* out)
    {
        NSData* table = [NSData dataWithContentsOfFile:@"table.bin"];
        NSData* requests = [NSData dataWithContentsOfFile:@"probes.bin"];
        if (table.length != 256*256*16 || !requests.length || requests.length % sizeof(Probe)
        ||  requests.length > 512*sizeof(Probe))
            return false;
        std::vector<Probe> probes(requests.length/sizeof(Probe));
        std::memcpy(probes.data(),requests.bytes,requests.length);
        const ReflectanceBasis basis{static_cast<const float*>(table.bytes),uint32_t(table.length)};
        Study study(host);
        if (!study.setup(probes.data(),uint32_t(probes.size()),argv))
            return false;
        host.report[@"reads"] = [NSMutableArray array];
        for (unsigned i = 0; i < probes.size(); ++i)
        {
            const Probe& p = probes[i];
            if (p.first >= capacity || p.count > capacity-p.first || p.pipeline >= 4)
                return false;
            if ((!i || probes[i-1].pipeline != p.pipeline) && !study.configure(p.pipeline,programs,basis))
                return false;
            for (auto lights : {study.scenes[0].lights,study.scenes[1].lights,controls})
            {
                if (!study.measure(p,i,lights,out))
                {
                    std::fprintf(stderr,"failed receiver %u\n",i);
                    return false;
                }
            }
        }
        for (auto& asset : study.assets)
            if (destroyAsset(*study.ctx,asset) != S::Ok)
                return false;
        return true;
    }
}

int main(int argc, char** argv)
{
    @autoreleasepool
    {
        MetalHost host;
        MetalPrograms programs;
        bool ok = argc == 3 && host.identify()
            && programs.load(host.report,@[@"punctual",@"punctual-environment",@"surface",@"environment"])
            && host.open(@"Light measurements",false,NSMakeSize(256,128)) && host.drain();
        if (ok)
        {
            host.report[@"before"] = host.counts();
            FILE* out = std::fopen("pixels.bin","wb");
            ok = out && run(host,programs,argv,out);
            if (out)
                ok &= std::fclose(out) == 0;
            ok &= host.drain();
            host.report[@"after"] = host.counts();
            ok &= [host.report[@"before"] isEqual:host.report[@"after"]];
        }
        return host.close(ok) ? 0 : 1;
    }
}
