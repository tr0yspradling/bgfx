// ENV-04. A single frame must keep the selected handles and transform intact.
#include "../m1/mock_device.h"
#include "../../../examples/pbr-common/environment_macos.h"
#include <limits>

int main(int argc,char** argv)
{
    using namespace bgfx;
    using namespace bgfx::pbr;
    using S=ValidationStatus;
    CHECK(argc==7);
    static_assert(kInterfaceRevision==8);
    static_assert(unsigned(LightingMode::SourceRadiance)==16 && unsigned(LightingMode::SpecularTotal)==20);
    Context* context=nullptr;
    Caps c{};
    c.rendererType=RendererType::Metal;
    c.limits.maxPrograms=64;
    c.limits.maxUniforms=16;
    c.limits.maxViews=32;
    c.limits.maxTextures=1024;
    c.limits.maxTextureSize=4096;
    c.limits.maxTextureSamplers=7;
    c.limits.maxFBAttachments=8;
    c.formats[TextureFormat::RGBA16F]=BGFX_CAPS_FORMAT_TEXTURE_CUBE
        | BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER | BGFX_CAPS_FORMAT_TEXTURE_2D;
    c.formats[TextureFormat::D24S8]=BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER;
    c.formats[TextureFormat::R32F]=c.formats[TextureFormat::RGBA32F]
        =c.formats[TextureFormat::RGBA8]=BGFX_CAPS_FORMAT_TEXTURE_2D;
    const ProgramHandle program{5};
    deviceCaps=&c;
    for (unsigned i=0;i<3;++i)
    {
        Caps limited=c;
        if (!i)
            limited.limits.maxTextureSamplers=6;
        else if (i==1)
            limited.limits.maxUniforms=15;
        else
            limited.formats[TextureFormat::RGBA8]=0;
        CHECK(create(context,&limited)==S::Ok);
        CHECK(configureEnvironmentLighting(*context,program)==S::UnsupportedColor);
        CHECK(destroy(context)==S::Ok && !uniforms && !textures);
    }
    CHECK(create(context,&c)==S::Ok);
    CHECK(configureEnvironmentLighting(*context,program,LightVariant::Punctual)==S::UnsupportedColor);
    CHECK(configureEnvironmentLighting(*context,program)==S::Ok && uniforms==16);
    CHECK(destroy(context)==S::Ok && !uniforms && !textures);
    c.limits.maxUniforms=17;
    CHECK(create(context,&c)==S::Ok);
    auto& ctx=*context;
    CHECK(preflightEnvironmentLighting(ctx)==S::Ok);
    fault=Fault::Conflict;
    CHECK(preflightEnvironmentLighting(ctx)==S::MissingVariant);
    CHECK(configureEnvironmentLighting(ctx,program)==S::MissingVariant && !uniforms);
    fault=Fault::None;
    CHECK(configureEnvironmentLighting(ctx,{4})==S::MissingVariant); // ordinary surface
    CHECK(configureEnvironmentLighting(ctx,{64})==S::MissingVariant);
    CHECK(configureEnvironmentLighting(ctx,BGFX_INVALID_HANDLE)==S::MissingVariant);
    for (Fault f:{Fault::Uniform,Fault::Copy,Fault::Upload})
    {
        fault=f;
        CHECK(configureEnvironmentLighting(ctx,program)==S::AllocationFailed && !textures && !uniforms);
    }
    fault=Fault::None;
    EnvironmentFiles studio,outdoor;
    CHECK(studio.load(argv[1],argv[2],argv[3]) && outdoor.load(argv[4],argv[5],argv[6]));
    EnvironmentRef quiet{},sun{};
    CHECK(replaceEnvironment(ctx,studio.package(),studio.identity,quiet)==S::Ok);
    CHECK(replaceEnvironment(ctx,outdoor.package(),outdoor.identity,sun)==S::Ok);
    CHECK(textures==9);
    CHECK(configureEnvironmentLighting(ctx,program)==S::Ok && textures==10 && uniforms==16);
    CHECK(configureEnvironmentLighting(ctx,{4})==S::MissingVariant);
    CHECK(preflightLighting(ctx)==S::Ok);
    CHECK(configureLighting(ctx,program,{})==S::InvalidResource);

    ViewId views[]={9,10};
    FramePlan plan{views,2,{192,128},{192,128}};
    FrameTargets target;
    LitDraw draw{};
    draw.count=3;
    const SurfaceVertex vertices[]={{{0,0,0},{0,0,1},{0,0}},{{1,0,0},{0,0,1},{1,0}},{{0,1,0},{0,0,1},{0,1}}};
    CHECK(createSurface(ctx,vertices,3,draw.surface)==S::Ok);
    CHECK(createMaterial(ctx,{},draw.material)==S::Ok);
    Encoder encoder;
    const float nan=std::numeric_limits<float>::quiet_NaN();
    unsigned rejected=0;
    for (auto ref:{quiet,sun,quiet})
    {
        EnvironmentInfo info{};
        CHECK(inspectEnvironment(ctx,ref,info)==S::Ok);
        CHECK(prepareFrame(ctx,plan,target)==S::Ok);
        CHECK(preflightEnvironmentLighting(ctx)==S::InvalidState);
        CHECK(configureEnvironmentLighting(ctx,program)==S::InvalidState);
        Lighting light;
        CHECK(setLighting(ctx,light)==S::StaleHandle);
        light.environment.handle=ref;
        light.scattering=Scattering::Compensated;
        light.environment.intensity=.875f;
        const auto invalid=[&](const Lighting& f)
        {
            CHECK(setLighting(ctx,f)==S::InvalidResource);
            ++rejected;
        };
        auto bad=light;
        ++bad.environment.handle.generation;
        CHECK(setLighting(ctx,bad)==S::StaleHandle);
        bad=light; bad.uniformSky[1]=.5f; invalid(bad);
        bad=light; bad.environment.rotation[3]=0; invalid(bad);
        bad=light; bad.environment.rotation[1]=nan; invalid(bad);
        bad=light; bad.environment.intensity=-1; invalid(bad);
        bad=light; bad.environment.intensity=nan; invalid(bad);
        bad=light; bad.environment.intensity=std::numeric_limits<float>::max(); invalid(bad);
        bad=light; bad.environment.intensity=1.e28f; bad.storageScale=1.e9f; invalid(bad);
        light.mode=LightingMode::Environment;
        light.environment.rotation[1]=light.environment.rotation[3]=7;
        CHECK(setLighting(ctx,light)==S::Ok);
        light.environment.handle={};
        light.environment.rotation[3]=nan;
        light.environment.intensity=0;
        CHECK(setLighting(ctx,light)==S::InvalidState && destroyEnvironment(ctx,ref)==S::InvalidState);
        CHECK(submitLit(ctx,encoder,draw)==S::Ok);
        const unsigned positions[]={3,4,5,2,6};
        for (unsigned i=0;i<5;++i)
            CHECK(boundTextures[positions[i]].idx==info.textures[i].idx);
        CHECK(std::abs(lastRotation[1]+.70710678f)<1.e-6f && std::abs(lastRotation[3]-.70710678f)<1.e-6f);
        CHECK(lastPeak[3]==.875f && lastSun[3]==info.sharpness);
        for (unsigned i=0;i<3;++i)
            CHECK(lastPeak[i]==info.peak[i] && lastSun[i]==info.axis[i]);
        CHECK(finishFrame(ctx)==S::Ok);
    }
    CHECK(litSubmissions==3);
    // LIGHT-01 adds one array uniform without displacing the seven sky bindings.
    CHECK(preflightEnvironmentLighting(ctx,LightVariant::Punctual)==S::Ok);
    CHECK(configureEnvironmentLighting(ctx,program,LightVariant::Punctual)==S::Ok && uniforms==17);
    CHECK(prepareFrame(ctx,plan,target)==S::Ok);
    Lighting combined;
    combined.environment.handle=quiet;
    PunctualLight point;
    point.intensity=100;
    CHECK(setLighting(ctx,combined,&point,1)==S::Ok);
    CHECK(submitLit(ctx,encoder,draw)==S::Ok && lastLocal[4]==100 && litSubmissions==4);
    CHECK(finishFrame(ctx)==S::Ok);
    CHECK(configureEnvironmentLighting(ctx,program)==S::Ok && uniforms==16);
    CHECK(destroyEnvironment(ctx,sun)==S::Ok && destroyEnvironment(ctx,quiet)==S::Ok);
    CHECK(prepareFrame(ctx,plan,target)==S::Ok);
    Lighting expired;
    expired.environment.handle=quiet;
    CHECK(setLighting(ctx,expired)==S::StaleHandle);
    CHECK(finishFrame(ctx)==S::Ok && destroy(context)==S::Ok);
    CHECK(!buffers && !textures && !framebuffers && !uniforms);

    CHECK(create(context,&c)==S::Ok);
    static float table[256*256*4];
    std::memcpy(table,studio.package().textures[BasisTable].data+68,sizeof(table));
    CHECK(configureLighting(*context,{4},{table,sizeof(table)})==S::Ok);
    CHECK(replaceEnvironment(*context,studio.package(),studio.identity,quiet={})==S::Ok);
    CHECK(prepareFrame(*context,plan,target)==S::Ok);
    Lighting wrong;
    wrong.environment.handle=quiet;
    CHECK(setLighting(*context,wrong)==S::MissingVariant);
    wrong={};
    wrong.mode=LightingMode::SourceRadiance;
    CHECK(setLighting(*context,wrong)==S::MissingVariant);
    CHECK(finishFrame(*context)==S::Ok);
    CHECK(destroy(context)==S::Ok && !textures && !uniforms && !framebuffers);
    std::printf("snapshots=3 invalid=%u stale=ok incompatible=ok live=0 punctual=ok\n",rejected);
}
