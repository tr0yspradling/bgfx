// CPU-only fault injection for immutable frame state, uploads and submission.
#include "../m1/mock_device.h"
#include <limits>

int main(int argc, char** argv)
{
    using namespace bgfx;
    using namespace bgfx::pbr;
    using S = ValidationStatus;
    CHECK(argc == 2);
    static float table[256*256*4];
    FILE* file = std::fopen(argv[1], "rb");
    CHECK(file && std::fread(table,sizeof(table),1,file) == 1 && std::fgetc(file) == EOF);
    std::fclose(file);
    Caps caps{};
    caps.rendererType = RendererType::Metal;
    caps.limits.maxViews = 32;
    caps.limits.maxTextures = 1024;
    caps.limits.maxPrograms = 128;
    caps.limits.maxUniforms = 64;
    caps.limits.maxTextureSamplers = 3;
    caps.limits.maxFBAttachments = 8;
    caps.limits.maxTextureSize = 4096;
    caps.formats[TextureFormat::RGBA16F] = caps.formats[TextureFormat::RGBA32F]
        = BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER | BGFX_CAPS_FORMAT_TEXTURE_2D;
    caps.formats[TextureFormat::D24S8] = BGFX_CAPS_FORMAT_TEXTURE_FRAMEBUFFER;
    caps.formats[TextureFormat::RGBA8] = BGFX_CAPS_FORMAT_TEXTURE_2D;
    deviceCaps = &caps;
    Context* ctx = nullptr;
    constexpr ProgramHandle program{4};
    const ReflectanceBasis basis{table,sizeof(table)};
    CHECK(create(ctx,&caps) == S::Ok);
    Lighting light{};
    light.orthographic = true;
    CHECK(setLighting(*ctx,light) == S::InvalidState);
    CHECK(configureLighting(*ctx,BGFX_INVALID_HANDLE,basis) == S::MissingVariant);
    CHECK(configureLighting(*ctx,{128},basis) == S::MissingVariant);
    CHECK(configureLighting(*ctx,program,{}) == S::InvalidResource);
    CHECK(configureLighting(*ctx,program,{table,sizeof(table)-1}) == S::InvalidResource);
    CHECK(configureLighting(*ctx,program,{table,sizeof(table),1}) == S::InvalidResource);
    const float nan = std::numeric_limits<float>::quiet_NaN();
    const auto corrupt = [&](unsigned index,float value)
    {
        const float prior = table[index];
        table[index] = value;
        CHECK(configureLighting(*ctx,program,basis) == S::InvalidResource);
        table[index] = prior;
    };
    corrupt(0,nan);
    corrupt(9151,-1);
    corrupt(912,1.001f);
    corrupt(3,1-table[2]);
    corrupt(10,.5f);
    CHECK(!attempts && !uniforms);
    CHECK(preflightLighting(*ctx) == S::Ok);
    fault = Fault::Conflict;
    CHECK(preflightLighting(*ctx) == S::MissingVariant);
    CHECK(configureLighting(*ctx,program,basis) == S::MissingVariant && !uniforms && !attempts);
    fault = Fault::None;
    CHECK(configureLighting(*ctx,{7},basis) == S::MissingVariant && !uniforms && !attempts);

    const ViewId ids[] = {9,10};
    FramePlan plan{ids,2,{64,64},{64,64}};
    FrameTargets target;
    CHECK(prepareFrame(*ctx,plan,target) == S::Ok);
    CHECK(setLighting(*ctx,light) == S::MissingVariant);
    CHECK(configureLighting(*ctx,program,basis) == S::InvalidState);
    CHECK(finishFrame(*ctx) == S::Ok);
    for (auto f : {Fault::Uniform, Fault::Basis, Fault::Upload, Fault::Copy})
    {
        fault = f;
        CHECK(configureLighting(*ctx,program,basis) == S::AllocationFailed);
        CHECK(textures == 2 && !uniforms);
    }
    fault = Fault::None;
    CHECK(configureLighting(*ctx,program,basis) == S::Ok && uniforms && textures == 4);
    const unsigned resident = uniforms;
    TextureRef alias;
    CHECK(registerTexture(*ctx,lastBasis,alias) == S::InvalidResource);
    CHECK(registerTexture(*ctx,lastWhite,alias) == S::InvalidResource);
    fault = Fault::Uniform;
    CHECK(configureLighting(*ctx,{6},basis) == S::AllocationFailed);
    CHECK(textures == 4 && uniforms == resident);
    fault = Fault::None;
    SurfaceVertex vertices[] = {{{0,0,0},{0,0,1},{0,0}}, {{1,0,0},{0,0,1},{1,0}}, {{0,1,0},{0,0,1},{0,1}}};
    LitDraw draw;
    draw.count = 3;
    CHECK(createSurface(*ctx,nullptr,3,draw.surface) == S::InvalidResource);
    CHECK(createSurface(*ctx,vertices,2,draw.surface) == S::InvalidResource);
    CHECK(createSurface(*ctx,vertices,UINT32_MAX,draw.surface) == S::InvalidResource);
    vertices[0].position[0] = nan;
    CHECK(createSurface(*ctx,vertices,3,draw.surface) == S::InvalidResource);
    vertices[0].position[0] = 0;
    vertices[1].uv[1] = nan;
    CHECK(createSurface(*ctx,vertices,3,draw.surface) == S::InvalidResource);
    vertices[1].uv[1] = 0;
    for (float x : {0.0f, nan, .1f, 50.0f})
    {
        vertices[2].normal[2] = x;
        CHECK(createSurface(*ctx,vertices,3,draw.surface) == S::InvalidResource);
    }
    vertices[2].normal[2] = 1;
    fault = Fault::Vertex;
    CHECK(createSurface(*ctx,vertices,3,draw.surface) == S::AllocationFailed && !draw.surface.epoch);
    fault = Fault::None;
    CHECK(createSurface(*ctx,vertices,3,draw.surface) == S::Ok && buffers == 1);
    CHECK(createMaterial(*ctx,{},draw.material) == S::Ok);
    Encoder encoder;
    CHECK(submitLit(*ctx,encoder,draw) == S::InvalidState);
    CHECK(prepareFrame(*ctx,plan,target) == S::Ok);
    CHECK(submitLit(*ctx,encoder,draw) == S::InvalidState);
    CHECK(destroySurface(*ctx,draw.surface) == S::InvalidState);
    SurfaceRef blocked;
    CHECK(createSurface(*ctx,vertices,3,blocked) == S::InvalidState);
    const auto invalid = [&](Lighting value) { CHECK(setLighting(*ctx,value) == S::InvalidResource); };
    Lighting bad = light;
    bad.eye[2] = 0; invalid(bad);
    bad = light; bad.eye[1] = nan; invalid(bad);
    bad = light; bad.toLight[2] = 0; invalid(bad);
    bad = light; bad.toLight[2] = nan; invalid(bad);
    bad = light; bad.illuminance[1] = nan; invalid(bad);
    bad = light; bad.illuminance[2] = -1; invalid(bad);
    bad = light; bad.storageScale = 0; invalid(bad);
    bad = light; bad.storageScale = nan; invalid(bad);
    bad = light; bad.mode = LightingMode(100); invalid(bad);
    bad = light; bad.uniformSky[1] = nan; invalid(bad);
    bad = light; bad.uniformSky[2] = -1; invalid(bad);
    bad = light; bad.uniformSky[0] = std::numeric_limits<float>::max(); bad.storageScale = 2; invalid(bad);
    bad = light; bad.scattering = Scattering(2); invalid(bad);
    CHECK(light.scattering == Scattering::Single && light.uniformSky[0] == 0);
    light.scattering = Scattering::Compensated;
    light.uniformSky[1] = 1.5f;
    light.mode = LightingMode::EnvironmentMultiple;
    CHECK(setLighting(*ctx,light) == S::Ok);
    light.uniformSky[1] = nan;
    light.illuminance[0] = nan; // A successful snapshot must be independent of the caller.
    CHECK(setLighting(*ctx,light) == S::InvalidState);
    LitDraw wrong = draw;
    ++wrong.surface.epoch;
    CHECK(submitLit(*ctx,encoder,wrong) == S::StaleHandle);
    wrong = draw; ++wrong.material.generation;
    CHECK(submitLit(*ctx,encoder,wrong) == S::StaleHandle);
    wrong = draw; wrong.first = UINT32_MAX;
    CHECK(submitLit(*ctx,encoder,wrong) == S::InvalidResource);
    wrong = draw; wrong.count = 2;
    CHECK(submitLit(*ctx,encoder,wrong) == S::InvalidResource);
    wrong = draw; wrong.model[0] = 2;
    CHECK(submitLit(*ctx,encoder,wrong) == S::InvalidResource);
    wrong = draw; wrong.model[10] = -1;
    CHECK(submitLit(*ctx,encoder,wrong) == S::InvalidResource);
    wrong = draw; wrong.model[4] = .5f;
    CHECK(submitLit(*ctx,encoder,wrong) == S::InvalidResource);
    wrong = draw; wrong.model[12] = nan;
    CHECK(submitLit(*ctx,encoder,wrong) == S::InvalidResource);
    wrong = draw; wrong.model[3] = 3; // Row-major translation.
    CHECK(submitLit(*ctx,encoder,wrong) == S::InvalidResource);
    CHECK(!commands);
    CHECK(submitLit(*ctx,encoder,draw) == S::Ok && commands && litSubmissions == 1);
    CHECK(lastSky[0] == 0 && lastSky[1] == 1.5f && lastSky[2] == 0 && lastSky[3] == 1);
    draw.model[12] = 1;
    CHECK(submitLit(*ctx,encoder,draw) == S::Ok);
    draw.model[0] = draw.model[5] = 0;
    draw.model[1] = 1; draw.model[4] = -1;
    CHECK(submitLit(*ctx,encoder,draw) == S::Ok);
    draw.model[1] = 2; draw.model[4] = -2; draw.model[10] = 2;
    CHECK(submitLit(*ctx,encoder,draw) == S::Ok && litSubmissions == 4);
    CHECK(finishFrame(*ctx) == S::Ok);
    CHECK(prepareFrame(*ctx,plan,target) == S::Ok);
    CHECK(submitLit(*ctx,encoder,draw) == S::InvalidState);
    CHECK(finishFrame(*ctx) == S::Ok);
    const auto stale = draw.surface;
    CHECK(destroySurface(*ctx,stale) == S::Ok && !buffers);
    CHECK(createSurface(*ctx,vertices,3,draw.surface) == S::Ok);
    CHECK(destroySurface(*ctx,stale) == S::StaleHandle && buffers == 1);
    CHECK(configureLighting(*ctx,program,basis) == S::Ok && uniforms == resident && textures == 4);
    // A legacy surface cannot consume a light list or its meter views.
    PunctualLight lamps[10]{};
    CHECK(prepareFrame(*ctx,plan,target) == S::Ok);
    CHECK(setLighting(*ctx,{},lamps,1) == S::MissingVariant);
    Lighting meter{};
    meter.mode = LightingMode::Illuminance;
    CHECK(setLighting(*ctx,meter) == S::MissingVariant);
    CHECK(finishFrame(*ctx) == S::Ok);

    CHECK(preflightLighting(*ctx,LightVariant::Punctual) == S::Ok);
    CHECK(configureLighting(*ctx,program,basis,LightVariant::Punctual) == S::Ok);
    CHECK(prepareFrame(*ctx,plan,target) == S::Ok);
    const auto before = commands;
    CHECK(setLighting(*ctx,meter,nullptr,1) == S::InvalidResource);
    CHECK(setLighting(*ctx,meter,lamps,9) == S::LightLimit);
    lamps[0].type = lamps[1].type = PunctualLight::Type::Directional;
    CHECK(setLighting(*ctx,meter,lamps,2) == S::LightLimit);
    lamps[1].type = PunctualLight::Type::Spot;
    auto& spot = lamps[1];
    spot.range = -1;
    CHECK(setLighting(*ctx,meter,lamps,2) == S::InvalidResource);
    spot.range = 5;
    spot.innerConeAngle = spot.outerConeAngle;
    CHECK(setLighting(*ctx,meter,lamps,2) == S::InvalidResource);
    spot.innerConeAngle = 0;
    spot.outerConeAngle = 1.e-6f; // Both cosines round to one.
    CHECK(setLighting(*ctx,meter,lamps,2) == S::InvalidResource);
    spot.outerConeAngle = 1;
    spot.direction[2] = 0;
    CHECK(setLighting(*ctx,meter,lamps,2) == S::InvalidResource);
    spot.direction[2] = -2;
    spot.intensity = std::numeric_limits<float>::max();
    CHECK(setLighting(*ctx,meter,lamps,2) == S::InvalidResource);
    spot.intensity = 100;
    spot.color[1] = .25f;
    spot.position[2] = nan;
    CHECK(setLighting(*ctx,meter,lamps,2) == S::InvalidResource);
    spot.position[2] = 1;
    CHECK(setLighting(*ctx,meter,lamps,10) == S::LightLimit && commands == before);
    lamps[8].intensity = 42;
    CHECK(setLighting(*ctx,meter,lamps,9) == S::Ok);
    lamps[8].intensity = spot.range = nan;
    CHECK(submitLit(*ctx,encoder,draw) == S::Ok);
    CHECK(lastLocal[2] == 1 && lastLocal[3] == 5 && lastLocal[5] == 25 && lastLocal[10] == -1);
    CHECK(lastLocal[88] == 42 && lastLocal[95] == -2);
    CHECK(finishFrame(*ctx) == S::Ok);
    CHECK(destroy(ctx) == S::Ok && !textures && !framebuffers && !uniforms && !buffers);
    --caps.limits.maxTextureSamplers;
    CHECK(create(ctx,&caps) == S::Ok);
    CHECK(configureLighting(*ctx,program,basis) == S::UnsupportedColor);
    CHECK(destroy(ctx) == S::Ok);
    std::puts("lighting lifecycle passed");
}
