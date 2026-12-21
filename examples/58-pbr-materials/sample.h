// Native sample helpers. PBR owns neither presentation nor the frame loop.
#pragma once
#include "../pbr-common/metal_host.h"
#include "../pbr-common/programs.h"
#include "../../tests/pbr/common/readback.h"
#include "display.h"
#include "type_macos.h"
#include "shapes.h"
#include <chrono>

namespace sample
{
    using Status = pbr::ValidationStatus;
    constexpr float pi = std::numbers::pi_v<float>;

    struct Mesh
    {
        pbr::SurfaceRef surface;
        uint32_t count = 0;

        bool init(pbr::Context& ctx, const shapes::Mesh& vertices)
        {
            count = uint32_t(vertices.size());
            return pbr::createSurface(ctx,vertices.data(),count,surface) == Status::Ok;
        }

        bool draw(pbr::Context& ctx, bgfx::Encoder& encoder, pbr::MaterialRef material,
                  float x, float y, float z, float scale = 1) const
        {
            pbr::LitDraw draw{surface,material,0,count};
            draw.model[0] = draw.model[5] = draw.model[10] = scale;
            draw.model[12] = x;
            draw.model[13] = y;
            draw.model[14] = z;
            return pbr::submitLit(ctx,encoder,draw) == Status::Ok;
        }
    };

    // Column vectors, RH, camera at the origin looking down -Z. Logical
    // focal length is measured on the 1920 x 1280 design at a 1:1 scale.
    inline void camera(const pbr::FrameTargets& target, float focal)
    {
        const auto w = target.size.width;
        const auto h = target.size.height;
        const float f = focal*std::min(w/1920.f,h/1280.f);
        constexpr float nearPlane = .05f, farPlane = 50.f;
        constexpr float q = farPlane/(nearPlane-farPlane);
        const float projection[] = {2*f/w,0,0,0, 0,2*f/h,0,0, 0,0,q,-1, 0,0,q*nearPlane,0};
        bgfx::setViewFrameBuffer(1,target.framebuffer);
        bgfx::setViewRect(1,0,0,uint16_t(w),uint16_t(h));
        bgfx::setViewClear(1,BGFX_CLEAR_COLOR | BGFX_CLEAR_DEPTH,0,1.f);
        bgfx::setViewTransform(1,nullptr,projection);
    }

    inline bool gradient(pbr::Context& ctx, pbr::TextureRef& ref)
    {
        uint8_t texels[256][4];
        for (unsigned i = 0; i < 256; ++i)
        {
            texels[i][0] = 0;
            texels[i][1] = uint8_t(i);
            texels[i][2] = 255;
            texels[i][3] = 255;
        }
        return pbr::reserveTexture(ctx,ref) == Status::Ok
            && pbr::completeMaterialTexture(ctx,ref,pbr::MaterialMap::MetallicRoughness,
                                             256,1,texels,sizeof(texels)) == Status::Ok;
    }

    inline bool table(pbr::Context& ctx, bgfx::ProgramHandle program)
    {
        static_assert(sizeof(float)==4);
        std::vector<float> data(256*256*4);
        FILE* file = std::fopen("table.bin","rb");
        if (!file)
            return false;
        const bool complete = std::fread(data.data(),sizeof(float),data.size(),file)==data.size()
            && std::fgetc(file)==EOF;
        std::fclose(file);
        return complete && pbr::configureLighting(ctx,program,{data.data(),uint32_t(data.size()*4)})==Status::Ok;
    }

    inline bool save(NSString* path, const void* data, size_t size)
    {
        if (!data)
            return false;
        NSData* bytes = [NSData dataWithBytesNoCopy:const_cast<void*>(data) length:size freeWhenDone:NO];
        return [bytes writeToFile:path atomically:YES];
    }

    // Queue after both scene and resolve. Pin the storage, even on failure.
    inline bool captureFrame(MetalHost& host, Display& display, const pbr::FrameTargets& target,
                             NSString* name, Report row, bool retainSamples)
    {
        capture::Readback hdr, samples;
        const uint32_t w = host.swap.width, h = host.swap.height;
        if (!hdr.allocate(uint16_t(w),uint16_t(h),Format::RGBA32F)
            || (retainSamples && !samples.allocate(uint16_t(target.size.width),
                                                   uint16_t(target.size.height),Format::RGBA32F))
            || !hdr.queue(3,display.resolved))
            return false;
        const bool extra = retainSamples && samples.queue(3,target.color);
        host.capture();
        bool ok = host.frame();
        row[@"submission"] = @(host.last);
        ok &= host.frame();
        row[@"profile"] = MetalHost::profile();
        while (hdr.waiting(host.last) || samples.waiting(host.last))
            ok &= host.frame();
        const auto* data = hdr.take(host.last);
        const auto* high = samples.take(host.last);
        row[@"name"] = name;
        row[@"width"] = @(w);
        row[@"height"] = @(h);
        row[@"ss"] = @(target.size.width / w);
        row[@"ready"] = @(hdr.completion());
        row[@"taken"] = @(host.last);
        if (!ok || !data || extra != retainSamples || host.screenshot.length != size_t(w)*h*4)
            return false;
        if (extra && !save(@"subsamples.rgba32f",high,samples.size()))
            return false;
        if (!save([name stringByAppendingString:@".rgba32f"],data,hdr.size())
            || ![host.screenshot writeToFile:[name stringByAppendingString:@".bgra"] atomically:YES])
            return false;
        host.screenshot = nil;
        [(NSMutableArray*)host.report[@"shots"] addObject:row];
        return true;
    }

    template <class Scene>
    bool play(MetalHost& host, Scene& scene)
    {
        using Clock = std::chrono::steady_clock;
        auto prior = Clock::now();
        const bool trace = std::getenv("PBR_TRACE_INPUTS") != nullptr;
        while (!host.quit)
        {
            @autoreleasepool
            {
                host.events([&](unichar key)
                {
                    scene.key(key);
                    if (trace)
                        std::fprintf(stderr,"input %u after frame %u\n",unsigned(key),host.last);
                });
                if (host.quit)
                    break;
                const auto size = host.resize();
                if (!size.width || !size.height)
                {
                    [NSThread sleepForTimeInterval:.05];
                    prior = Clock::now();
                    continue;
                }
                const auto now = Clock::now();
                scene.tick(std::min(.1,std::chrono::duration<double>(now-prior).count()));
                prior = now;
                if (!scene.render(host,size,nil))
                    return false;
            }
        }
        return true;
    }
}
