// ENV-02. Fault each upload and ensure replacement never publishes partial resources.
#include "../m1/mock_device.h"
#include "../../../examples/pbr-common/environment_macos.h"

using namespace bgfx;
using namespace bgfx::pbr;
using S = ValidationStatus;

static Caps nativeCaps()
{
    Caps c{};
    c.rendererType=RendererType::Metal;
    c.limits.maxViews=32;
    c.limits.maxTextures=1024;
    c.limits.maxTextureSize=4096;
    c.limits.maxTextureSamplers=16;
    c.limits.maxFBAttachments=8;
    c.formats[TextureFormat::RGBA16F]=BGFX_CAPS_FORMAT_TEXTURE_CUBE
        | BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER | BGFX_CAPS_FORMAT_TEXTURE_2D;
    c.formats[TextureFormat::D24S8]=BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER;
    c.formats[TextureFormat::R32F]=c.formats[TextureFormat::RGBA32F]=BGFX_CAPS_FORMAT_TEXTURE_2D;
    return c;
}

int main(int argc,char** argv)
{
    CHECK(argc==4);
    EnvironmentFiles files;
    CHECK(files.load(argv[1],argv[2],argv[3]));
    const auto package=files.package();
    const auto expected=files.identity;
    Context* ctx=nullptr;
    EnvironmentRef first{};
    EnvironmentInfo info{};
    const auto install=[&] { return replaceEnvironment(*ctx,package,expected,first); };
    const auto same=[](EnvironmentRef a,EnvironmentRef b)
    {
        return a.epoch==b.epoch && a.slot==b.slot && a.generation==b.generation;
    };
    Caps c{};
    deviceCaps=&c;
    for (int unsupported=0;unsupported<7;++unsupported)
    {
        c=nativeCaps();
        switch (unsupported)
        {
        case 0: c.limits.maxTextureSize=511; break;
        case 1: c.limits.maxTextureSamplers=6; break;
        case 2: c.formats[TextureFormat::RGBA16F]=BGFX_CAPS_FORMAT_TEXTURE_CUBE_EMULATED; break;
        case 3: c.formats[TextureFormat::RGBA32F]=0; break;
        case 4: c.formats[TextureFormat::R32F]=0; break;
        case 5: c.limits.maxTextures=4; break;
        case 6: fault=Fault::UnsupportedTexture; break;
        }
        CHECK(create(ctx,&c)==S::Ok);
        CHECK(install()==S::UnsupportedColor && same(first,{}));
        CHECK(destroy(ctx)==S::Ok && !textures && !attempts && !copies);
    }
    c=nativeCaps();
    fault=Fault::None;
    CHECK(create(ctx,&c)==S::Ok);
    CHECK(inspectEnvironment(*ctx,first,info)==S::StaleHandle);
    auto wrong=expected;
    wrong.key[31]^=1;
    CHECK(replaceEnvironment(*ctx,package,wrong,first)==S::InvalidResource && !attempts && !copies);
    unsigned failures=0;
    for (unsigned phase=0;phase<2;++phase)
    {
        const auto saved=first;
        for (unsigned i=1;i<=(phase ? 4u : 5u);++i)
        {
            for (bool copyFailure:{false,true})
            {
                failTextureAt=copyFailure ? 0 : attempts+i;
                failCopyAt=copyFailure ? copies+i : 0;
                CHECK(install()==S::AllocationFailed && same(saved,first));
                CHECK(textures==phase*5);
                if (phase)
                {
                    EnvironmentInfo active{};
                    CHECK(inspectEnvironment(*ctx,first,active)==S::Ok);
                    for (unsigned j=0;j<5;++j)
                        CHECK(live[info.textures[j].idx] && info.textures[j].idx==active.textures[j].idx);
                }
                ++failures;
                failTextureAt=failCopyAt=0;
            }
        }
        CHECK(install()==S::Ok && textures==5);
        CHECK(inspectEnvironment(*ctx,saved,info)==S::StaleHandle);
        if (phase)
        {
            CHECK(first.generation==saved.generation+1 && first.slot==saved.slot);
            for (unsigned j=0;j<5;++j)
                CHECK(live[info.textures[j].idx]==(j==3)); // identical, shared reflectance
            EnvironmentRef stale=saved;
            CHECK(replaceEnvironment(*ctx,package,expected,stale)==S::StaleHandle && same(stale,saved));
        }
        CHECK(inspectEnvironment(*ctx,first,info)==S::Ok);
        for (auto h:info.textures)
        {
            TextureRef alias{};
            CHECK(registerTexture(*ctx,h,alias)==S::InvalidResource);
            CHECK(registerMaterialTexture(*ctx,h,{32,32},MaterialMap::BaseColor,alias)==S::InvalidResource);
        }
    }
    const auto copyCount=copies;
    for (unsigned i=0;i<5;++i)
    {
        auto truncated=package;
        truncated.textures[i].size--;
        CHECK(replaceEnvironment(*ctx,truncated,expected,first)==S::InvalidResource && copies==copyCount);
    }
    EnvironmentRef more[7]{};
    for (auto& ref:more)
    {
        CHECK(replaceEnvironment(*ctx,package,expected,ref)==S::Ok);
        EnvironmentInfo second{};
        CHECK(inspectEnvironment(*ctx,ref,second)==S::Ok && second.textures[3].idx==info.textures[3].idx);
    }
    EnvironmentRef excess{};
    CHECK(textures==33 && replaceEnvironment(*ctx,package,expected,excess)==S::AllocationFailed);
    CHECK(destroyEnvironment(*ctx,more[1])==S::Ok && textures==29);
    CHECK(destroyEnvironment(*ctx,more[1])==S::StaleHandle);
    CHECK(replaceEnvironment(*ctx,package,expected,excess)==S::Ok && textures==33);
    CHECK(excess.slot==more[1].slot && excess.generation>more[1].generation);
    FrameTargets targets{};
    ViewId views[]={9};
    CHECK(prepareFrame(*ctx,{views,1,{256,128},{256,128}},targets)==S::Ok);
    CHECK(install()==S::InvalidState && destroyEnvironment(*ctx,first)==S::InvalidState);
    CHECK(inspectEnvironment(*ctx,first,info)==S::Ok && validateTargets(*ctx,targets)==S::Ok);
    CHECK(finishFrame(*ctx)==S::Ok);
    CHECK(destroyEnvironment(*ctx,first)==S::Ok && live[info.textures[3].idx]);
    CHECK(destroy(ctx)==S::Ok && !textures && !framebuffers);
    CHECK(create(ctx,&c)==S::Ok);
    CHECK(install()==S::StaleHandle && inspectEnvironment(*ctx,excess,info)==S::StaleHandle);
    first={};
    CHECK(install()==S::Ok && textures==5);
    c.rendererType=RendererType::Noop;
    CHECK(install()==S::DeviceLost);
    c.rendererType=RendererType::Metal;
    CHECK(inspectEnvironment(*ctx,first,info)==S::DeviceLost);
    CHECK(destroyEnvironment(*ctx,first)==S::DeviceLost);
    CHECK(destroy(ctx)==S::Ok && !textures && !framebuffers);
    std::printf("unsupported=7 rollback=%u live=0 stale=ok duplicate=ok epochs=ok\n",failures);
}
