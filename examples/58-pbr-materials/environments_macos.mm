// Example 58. Two independent environment packages, one fixed directional
// light and an orthographic material comparison. See run_review.py.
#include "sample.h"
#include "../pbr-common/environment_macos.h"
#include "study_labels.h"
#include "block.h"
#include "knot.h"
#include "porcelain.h"

namespace
{
    using namespace sample;
    using study::Mode;

    void setCamera(const pbr::FrameTargets& target)
    {
        const auto w=target.size.width, h=target.size.height;
        const float pixels=1000*std::min(w/1920.f,h/1280.f);
        constexpr float nearPlane=.05f, farPlane=10.f, q=1/(nearPlane-farPlane);
        const float projection[]={2*pixels/w,0,0,0, 0,2*pixels/h,0,0, 0,0,q,0, 0,0,q*nearPlane,1};
        bgfx::setViewFrameBuffer(1,target.framebuffer);
        bgfx::setViewRect(1,0,0,uint16_t(w),uint16_t(h));
        bgfx::setViewClear(1,BGFX_CLEAR_COLOR | BGFX_CLEAR_DEPTH,0,1.f);
        bgfx::setViewTransform(1,nullptr,projection);
    }

    struct Study : study::State
    {
        pbr::Context* context=nullptr;
        pbr::EnvironmentRef skies[2]{};
        pbr::EnvironmentInfo info[2]{};
        pbr::MaterialRef materials[6]{};
        bgfx::ProgramHandle surface=BGFX_INVALID_HANDLE;
        bgfx::UniformHandle panorama=BGFX_INVALID_HANDLE, yaw=BGFX_INVALID_HANDLE;
        bgfx::UniformHandle axis=BGFX_INVALID_HANDLE, peak=BGFX_INVALID_HANDLE;
        Mesh objects[3], ball, strip;
        Display display;
        unsigned width=0,height=0;
        bool redraw=true;
        FILE* movie=nullptr;

        ~Study()
        {
            if (context && pbr::destroy(context)!=Status::Ok)
                std::abort();
            if (bgfx::isValid(surface)) bgfx::destroy(surface);
            for (auto h : {panorama,yaw,axis,peak})
                if (bgfx::isValid(h)) bgfx::destroy(h);
        }

        bool init(const MetalPrograms& pack, const char** ids)
        {
            if (pbr::create(context,bgfx::getCaps())!=Status::Ok
                || pbr::preflightEnvironmentLighting(*context)!=Status::Ok)
                return false;
            surface=pack.create(@"environment");
            if (!bgfx::isValid(surface) || pbr::configureEnvironmentLighting(*context,surface)!=Status::Ok
                || !display.init(pack))
                return false;
            panorama=bgfx::createUniform("s_studySky",bgfx::UniformType::Sampler);
            yaw=bgfx::createUniform("u_studyYaw",bgfx::UniformType::Vec4);
            axis=bgfx::createUniform("u_studyAxis",bgfx::UniformType::Vec4);
            peak=bgfx::createUniform("u_studyPeak",bgfx::UniformType::Vec4);
            for (auto h : {panorama,yaw,axis,peak})
                if (!bgfx::isValid(h)) return false;
            for (unsigned i=0;i<2;++i)
            {
                EnvironmentFiles files;
                if (!files.load(i ? "outdoor" : "studio",ids[2*i],ids[2*i+1])
                    || pbr::replaceEnvironment(*context,files.package(),files.identity,skies[i])!=Status::Ok
                    || pbr::inspectEnvironment(*context,skies[i],info[i])!=Status::Ok)
                    return false;
            }
            pbr::Material entries[]={
                {{.58f,.052f,.026f,1},0,.48f}, {{.93f,.56f,.215f,1},1,.08f},
                {{.69f,.745f,.77f,1},0,.85f}, {{1,1,1,1},1,.06f},
                {{.18f,.18f,.18f,1},0,1}, {{.92f,.92f,.92f,1},1,1}
            };
            if (!gradient(*context,entries[5].metallicRoughnessMap))
                return false;
            for (unsigned i=0;i<6;++i)
                if (pbr::createMaterial(*context,entries[i],materials[i])!=Status::Ok)
                    return false;
            return objects[0].init(*context,shapes::block())
                && objects[1].init(*context,shapes::knot())
                && objects[2].init(*context,shapes::porcelain())
                && ball.init(*context,shapes::sphere(256,128))
                && strip.init(*context,shapes::sweep(.550f,.085f,128));
        }

        void key(unichar ch)
        {
            redraw=true;
            switch (ch)
            {
            case NSLeftArrowFunctionKey: turn(-15); break;
            case NSRightArrowFunctionKey: turn(15); break;
            default: State::key(ch); break;
            }
        }

        void tick(double dt)
        {
            const unsigned prior=study::heading(*this);
            State::tick(dt);
            redraw |= prior!=study::heading(*this);
        }

        bool draw(bgfx::Encoder& encoder)
        {
            constexpr float scale[]={.222f,.242f,.230f};
            for (int i=0;i<3;++i)
                if (!(spheres ? ball : objects[i]).draw(*context,encoder,materials[i],
                    (i-1)*.610f,.225f,-3,spheres ? .214f : scale[i]))
                    return false;
            return ball.draw(*context,encoder,materials[3],-.780f,-.339f,-3,.096f)
                && ball.draw(*context,encoder,materials[4],-.475f,-.339f,-3,.096f)
                && strip.draw(*context,encoder,materials[5],.310f,-.339f,-3);
        }

        void bindPanorama()
        {
            const auto& sky=info[outdoor];
            const float location[]={float(angle*std::numbers::pi/180.),intensity(),0,0};
            const float sun[]={sky.axis[0],sky.axis[1],sky.axis[2],sky.sharpness};
            const float radiance[]={sky.peak[0],sky.peak[1],sky.peak[2],0};
            bgfx::setTexture(2,panorama,sky.textures[pbr::SourceCube],BGFX_SAMPLER_UVW_CLAMP);
            bgfx::setUniform(yaw,location);
            bgfx::setUniform(axis,sun);
            bgfx::setUniform(peak,radiance);
        }

        bool render(MetalHost& host, pbr::Extent size, NSString* name)
        {
            const unsigned ss=name || movie ? 2 : 1;
            if (!display.resize(size.width,size.height,ss))
                return false;
            if (width!=size.width || height!=size.height)
            {
                width=size.width;
                height=size.height;
                redraw=true;
            }
            if (redraw && labels)
            {
                TypeLayer plate(width,height);
                study::annotate(plate,*this);
                if (!display.labels(plate.pixels()))
                    return false;
                redraw=false;
            }
            auto setup=light();
            setup.environment.handle=skies[outdoor];
            constexpr bgfx::ViewId views[]={1,2,3,4};
            const pbr::Extent raster{width*ss,height*ss};
            pbr::FrameTargets target;
            if (pbr::prepareFloatFrame(*context,{views,4,raster,raster},target)!=Status::Ok)
                return false;
            setCamera(target);
            bool ok=pbr::setLighting(*context,setup)==Status::Ok;
            if (auto* encoder=bgfx::begin())
            {
                ok=ok && draw(*encoder);
                bgfx::end(encoder);
            }
            else
                ok=false;
            const bool diagnostic=(choice>=6 && choice<=8) || mode()==Mode::Diagnostics;
            if (pbr::finishFrame(*context)!=Status::Ok || !ok
                || !display.draw(target.color,diagnostic,labels,[this](){bindPanorama();}))
                return false;
            if (movie)
            {
                host.capture();
                const auto bytes=size_t(width)*height*4;
                if (!host.frame() || !host.frame() || host.screenshot.length!=bytes
                    || std::fwrite(host.screenshot.bytes,1,bytes,movie)!=bytes)
                    return false;
                host.screenshot=nil;
                return true;
            }
            if (!name)
                return host.frame();

            auto vector=[](const float* f) { return @[@(f[0]),@(f[1]),@(f[2])]; };
            Report row=[@{@"mode":@(int(setup.mode)),@"sky":outdoor ? @"outdoor" : @"studio",
                @"labels":@(labels),@"spheres":@(spheres),@"orbit":@(orbit),@"angle":@(angle),
                @"light":vector(setup.toLight),@"lux":vector(setup.illuminance),@"eye":vector(setup.eye),
                @"intensity":@(setup.environment.intensity)} mutableCopy];
            return captureFrame(host,display,target,name,row,!outdoor && mode()==Mode::Normal);
        }

        bool replay(MetalHost& host, bool preview)
        {
            const pbr::Extent size=host.resize(2);
            if (size.width!=1920 || size.height!=1280)
                return false;
            host.report[@"shots"]=[NSMutableArray array];
            bgfx::setDebug(BGFX_DEBUG_PROFILER);
            for (NSString* sky in @[@"studio",@"outdoor"])
            {
                const auto shot=[&](NSString* suffix)
                {
                    @autoreleasepool { return render(host,size,[sky stringByAppendingString:suffix]); }
                };
                key('r');
                key(' ');
                if ([sky isEqual:@"outdoor"]) key('s');
                if (!shot(@"")) return false;
                if (preview) continue;
                for (int i=1;i<10;++i)
                    if (!shot([NSString stringWithFormat:@"-repeat-%d",i])) return false;
                int digit=2;
                for (NSString* suffix in @[@"-direct",@"-diffuse",@"-specular",@"-environment",
                    @"-normals",@"-base",@"-inputs",@"-prefilter",@"-irradiance"])
                {
                    key('0'+digit%10);
                    ++digit;
                    if (!shot(suffix)) return false;
                }
                key('f');
                if (!shot(@"-horizon")) return false;
                key('1'); key('g');
                if (!shot(@"-spheres")) return false;
                key('g'); key('h');
                if (!shot(@"-plain")) return false;
                key('h');
                for (int i=0;i<4;++i) key('-');
                if (!shot(@"-zero")) return false;
                key('5');
                for (int i=0;i<8;++i) key('+');
                if (!shot(@"-double")) return false;
                key('1');
                for (int i=0;i<4;++i) key('-');
                for (int i=1;i<=4;++i)
                {
                    key(' '); tick(6.); key(' ');
                    if (!shot([NSString stringWithFormat:@"-%d",90*i])) return false;
                }
            }
            bgfx::setDebug(BGFX_DEBUG_NONE);
            return true;
        }

        bool turns(MetalHost& host)
        {
            const pbr::Extent size=host.resize(1.5);
            if (size.width!=1440 || size.height!=960) return false;
            NSMutableArray* angles=[NSMutableArray array];
            for (NSString* sky in @[@"studio",@"outdoor"])
            {
                key('r');
                if ([sky isEqual:@"outdoor"]) key('\t');
                for (int pass=0;pass<2;++pass)
                {
                    NSString* file=[sky stringByAppendingPathExtension:pass ? @"wrap" : @"bgra"];
                    movie=std::fopen(file.fileSystemRepresentation,"wbx");
                    if (!movie) return false;
                    bool ok=true;
                    for (int i=0;ok && i<(pass ? 1 : 1440);++i)
                    {
                        @autoreleasepool
                        {
                            [angles addObject:@(angle)];
                            ok=render(host,size,nil);
                            tick(1./60.);
                        }
                    }
                    ok &= std::fclose(movie)==0;
                    movie=nullptr;
                    if (!ok) return false;
                }
            }
            host.report[@"turns"]=angles;
            return true;
        }
    };
}

int main(int argc, const char** argv)
{
    @autoreleasepool
    {
        if (argc!=6) return 2;
        const auto flag=[&](const char* value) { return std::strcmp(argv[1],value)==0; };
        const bool demo=flag("--demo") || flag("--outdoor");
        const bool preview=flag("--preview"), turn=flag("--turn");
        if (!demo && !turn && !preview && !flag("--capture")) return 2;
        MetalHost host;
        MetalPrograms pack;
        bool ok=host.identify() && pack.load(host.report,@[@"environment",@"resolve",@"display"])
            && host.open(@"Environment lighting  ·  Material study",demo,NSMakeSize(960,640)) && host.drain();
        if (ok)
        {
            if (!demo) [host.window orderBack:nil];
            NSArray* before=host.counts();
            {
                Study scene;
                if (flag("--outdoor")) scene.key('s');
                ok=scene.init(pack,argv+2) && (demo ? sample::play(host,scene) :
                    turn ? scene.turns(host) : scene.replay(host,preview));
            }
            ok &= host.drain();
            host.report[@"before"]=before;
            host.report[@"after"]=host.counts();
            ok &= [before isEqual:host.report[@"after"]];
        }
        return host.close(ok) ? 0 : 1;
    }
}
