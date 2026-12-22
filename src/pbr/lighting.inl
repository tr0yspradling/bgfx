#pragma once

#include "materials.inl"
#include <limits>

namespace bgfx::pbr::detail
{
    inline double inner(const float* _a, const float* _b)
    {
        return double(_a[0])*_b[0] + double(_a[1])*_b[1] + double(_a[2])*_b[2];
    }

    inline bool direction(float (&_v)[3])
    {
        const double squared = inner(_v,_v);
        if (!(squared > 0) || !std::isfinite(squared))
            return false;
        const double scale = 1.0/std::sqrt(squared);
        for (float& x : _v)
            x = float(x*scale);
        return true;
    }

    inline bool modelTransform(const float (&_m)[16])
    {
        for (float value : _m)
            if (!std::isfinite(value))
                return false;
        if (_m[3] || _m[7] || _m[11] || _m[15] != 1)
            return false;
        const float* x = _m;
        const float* y = x+4;
        const float* z = y+4;
        const double scale2 = inner(x,x);
        const double tol = scale2*1e-4;
        const double det = x[0]*(double(y[1])*z[2]-double(y[2])*z[1])
                         + x[1]*(double(y[2])*z[0]-double(y[0])*z[2])
                         + x[2]*(double(y[0])*z[1]-double(y[1])*z[0]);
        // Keep the transformed normal representable before normalization.
        return scale2 >= 1e-12 && scale2 <= 1e12 && det > 0
            && std::abs(inner(y,y)-scale2) <= tol && std::abs(inner(z,z)-scale2) <= tol
            && std::abs(inner(x,y)) <= tol && std::abs(inner(y,z)) <= tol && std::abs(inner(z,x)) <= tol;
    }

    inline SurfaceSlot* surfaceSlot(Context& _ctx, SurfaceRef _id)
    {
        if (_id.epoch != _ctx.epoch || _id.slot >= kSurfaceSlots)
            return nullptr;
        auto& slot = _ctx.surfaces[_id.slot];
        return isValid(slot.vertices) && slot.generation == _id.generation ? &slot : nullptr;
    }

    template<typename Read>
    inline bool validBasisValues(Read _at, bool _verifyMeans)
    {
        for (unsigned y = 0; y != 256; ++y)
        {
            const unsigned row = y*256*4;
            const float c = _at(row+2), d = _at(row+3);
            if (!normalized(c) || !normalized(d) || c+d >= 1 || c+d <= 0)
                return false;
            double meanA = 0, meanB = 0, lastA = 0, lastB = 0;
            for (unsigned x = 0; x != 256; ++x)
            {
                const unsigned index = row+4*x;
                const float a = _at(index), b = _at(index+1);
                if (!normalized(a) || !normalized(b) || a+b > 1 || _at(index+2) != c || _at(index+3) != d)
                    return false;
                if (_verifyMeans && x)
                {
                    // Integrate each segment with the 4*x^3 measure of
                    // x=sqrt(N.V). This also distinguishes the mean channels.
                    constexpr double den = 255.*255.*255.*255.;
                    const double j = x-1;
                    const double w = (4*j*j*j + 6*j*j + 4*j + 1)/den;
                    const double t = (2*j*j*j + 4*j*j + 3*j + .8)/den;
                    meanA += (w-t)*lastA + t*a;
                    meanB += (w-t)*lastB + t*b;
                }
                lastA = a;
                lastB = b;
            }
            if (_verifyMeans && (std::abs(meanA-c) >= 1.e-7 || std::abs(meanB-d) >= 1.e-7))
                return false;
        }
        // Unit Fresnel at the horizon, smooth normal incidence and the
        // rough normal-incidence integral 1-log(2) guard grid orientation.
        constexpr unsigned last = 256*256*4-4;
        return _at(1) > .9f && _at(4*255) > .999f
            && std::abs(_at(last)+_at(last+1)-.30685282f) <= .0005f;
    }

    inline bool validBasis(const ReflectanceBasis& _basis)
    {
        return _basis.revision == 2 && _basis.rgba && _basis.bytes == 256*256*4*sizeof(float)
            && validBasisValues([&](unsigned i) { return _basis.rgba[i]; }, false);
    }

    inline bool uploadSquare(TextureHandle& _out, TextureFormat::Enum _format, uint16_t _size,
                             const void* _data, uint32_t _bytes)
    {
        _out = createTexture2D(_size,_size,false,1,_format);
        if (!isValid(_out))
            return false;
        const auto* mem = bgfx::copy(_data,_bytes);
        if (!mem)
            return false;
        updateTexture2D(_out,0,0,0,0,_size,_size,mem);
        return true;
    }

    // Read-only access to the device registry lives alongside the bgfx API.
    bool checkBindings(ProgramHandle, const char* const*, uint16_t, uint16_t, uint16_t, const char*, uint16_t);
    constexpr const char* kLocalName = "u_pbrLocal";
    constexpr const char* kLightingNames[] = {
        "s_pbrBase", "s_pbrData", "s_pbrBasis", "u_pbrPaint", "u_pbrMaterial",
        "u_pbrEye", "u_pbrLight", "u_pbrLux", "u_pbrSky",
        "s_pbrSource", "s_pbrIrradiance", "s_pbrSpecular", "s_pbrCompact",
        "u_pbrRotation", "u_pbrSun", "u_pbrPeak"
    };
    static_assert(sizeof(kLightingNames)/sizeof(kLightingNames[0]) == LightingPipeline::Count);
    static_assert(LightingPipeline::Count <= 16);

    struct LightingBindings
    {
        uint16_t count, samplers, cubes;
        bool matches(ProgramHandle _program, LightVariant _variant) const
        {
            const char* extra = _variant == LightVariant::Punctual ? kLocalName : nullptr;
            return _variant <= LightVariant::Punctual
                && checkBindings(_program,kLightingNames,count,samplers,cubes,extra,LocalLights::vectors);
        }
    };

    inline LightingBindings lightingBindings(bool _packaged)
    {
        using P = LightingPipeline;
        constexpr uint16_t direct = (1u << P::Paint)-1;
        constexpr uint16_t cubes = 7u << P::Source;
        return _packaged ? LightingBindings{P::Count,direct | cubes | (1u << P::Compact),cubes}
                         : LightingBindings{P::Source,direct,0};
    }

    inline bool allocatePipeline(LightingPipeline& _out, const ReflectanceBasis* _basis, LightVariant _variant)
    {
        _out.packaged = !_basis;
        const auto bindings = lightingBindings(_out.packaged);
        for (unsigned i = 0; i < bindings.count; ++i)
        {
            const auto type = (bindings.samplers & (1u << i)) ? UniformType::Sampler : UniformType::Vec4;
            _out.uniforms[i] = createUniform(kLightingNames[i],type);
            if (!isValid(_out.uniforms[i]))
                return false;
        }
        if (_variant == LightVariant::Punctual)
        {
            _out.local = createUniform(kLocalName,UniformType::Vec4,LocalLights::vectors);
            if (!isValid(_out.local))
                return false;
        }
        const uint32_t white = 0xffffffff;
        return uploadSquare(_out.white,TextureFormat::RGBA8,1,&white,sizeof(white))
            && (!_basis || uploadSquare(_out.table,TextureFormat::RGBA32F,256,_basis->rgba,_basis->bytes));
    }

    inline bool environmentSupported(const Caps&);

    inline ValidationStatus preflight(Context& _ctx, bool _packaged, LightVariant _variant)
    {
        if (deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (_ctx.recording)
            return ValidationStatus::InvalidState;
        return lightingBindings(_packaged).matches(BGFX_INVALID_HANDLE,_variant)
            ? ValidationStatus::Ok : ValidationStatus::MissingVariant;
    }

    inline ValidationStatus configure(Context& _ctx, ProgramHandle _program, const ReflectanceBasis* _basis,
                                      LightVariant _variant)
    {
        if (deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (_ctx.recording)
            return ValidationStatus::InvalidState;
        const auto& caps = _ctx.caps;
        if (!isValid(_program) || _program.idx >= caps.limits.maxPrograms)
            return ValidationStatus::MissingVariant;
        if (_basis && !validBasis(*_basis))
            return ValidationStatus::InvalidResource;
        const auto bindings = lightingBindings(!_basis);
        if (caps.limits.maxUniforms < bindings.count + uint32_t(_variant == LightVariant::Punctual)
        ||  !(caps.formats[TextureFormat::RGBA8] & BGFX_CAPS_FORMAT_TEXTURE_2D)
        ||  !isTextureValid(0,false,1,TextureFormat::RGBA8,BGFX_TEXTURE_NONE))
            return ValidationStatus::UnsupportedColor;
        if (_basis)
        {
            if (caps.limits.maxTextureSamplers < 3 || caps.limits.maxTextureSize < 256
            ||  !(caps.formats[TextureFormat::RGBA32F] & BGFX_CAPS_FORMAT_TEXTURE_2D)
            ||  !isTextureValid(0,false,1,TextureFormat::RGBA32F,BGFX_TEXTURE_NONE))
                return ValidationStatus::UnsupportedColor;
        }
        else if (!environmentSupported(caps))
            return ValidationStatus::UnsupportedColor;
        if (!bindings.matches(_program,_variant))
            return ValidationStatus::MissingVariant;
        LightingPipeline next;
        next.program = _program;
        if (!allocatePipeline(next,_basis,_variant))
        {
            retire(next);
            return ValidationStatus::AllocationFailed;
        }
        retire(_ctx.pipeline);
        _ctx.pipeline = next;
        return ValidationStatus::Ok;
    }

    inline ValidationStatus snapshotEnvironment(Context& _ctx, Lighting& _frame)
    {
        auto& env = _frame.environment;
        const auto ref = env.handle;
        if (!_ctx.pipeline.packaged)
        {
            if (ref.epoch || ref.generation || ref.slot != UINT16_MAX
            ||  (_frame.mode >= LightingMode::SourceRadiance && _frame.mode <= LightingMode::SpecularTotal))
                return ValidationStatus::MissingVariant;
            return ValidationStatus::Ok;
        }
        if (!environmentSlot(_ctx,ref))
            return ValidationStatus::StaleHandle;
        for (float value : _frame.uniformSky)
            if (value != 0)
                return ValidationStatus::InvalidResource;
        // Up to one half-float residual and one half-range compact peak.
        const float limit = (2.0f*65504.0f)*env.intensity;
        if (!(env.intensity >= 0) || !std::isfinite(limit) || !std::isfinite(limit*_frame.storageScale))
            return ValidationStatus::InvalidResource;
        double norm = 0;
        for (float x : env.rotation)
            norm += double(x)*x;
        if (!(norm > 0) || !std::isfinite(norm))
            return ValidationStatus::InvalidResource;
        // Store the inverse rotation once for every draw in this snapshot.
        const double inverse = 1/std::sqrt(norm);
        for (unsigned i = 0; i < 4; ++i)
            env.rotation[i] = float(env.rotation[i]*(i == 3 ? inverse : -inverse));
        return ValidationStatus::Ok;
    }

    // Prepare the three vec4s per local source once, before any draw.
    // An explicit list owns the directional slot too, including an absent sun.
    inline ValidationStatus snapshotLights(Lighting& _frame, LocalLights& _local,
                                            const PunctualLight* _lights, uint32_t _count)
    {
        if (_count > kMaxLocalLights+1)
            return ValidationStatus::LightLimit;
        if (_count && !_lights)
            return ValidationStatus::InvalidResource;
        using Type = PunctualLight::Type;
        bool sun = false;
        _frame.toLight[0] = _frame.toLight[1] = 0;
        _frame.toLight[2] = 1;
        for (float& x : _frame.illuminance)
            x = 0;
        double maximum[3]{};
        for (uint32_t i = 0; i < _count; ++i)
        {
            PunctualLight light = _lights[i];
            const bool directional = light.type == Type::Directional;
            const bool spot = light.type == Type::Spot;
            if (directional ? sun : _local.count == kMaxLocalLights)
                return ValidationStatus::LightLimit;
            if (light.type > Type::Spot || !(light.intensity >= 0) || !std::isfinite(light.intensity)
            ||  !(light.range >= 0) || !std::isfinite(light.range) || (directional && light.range != 0)
            ||  ((spot || directional) && !direction(light.direction)))
                return ValidationStatus::InvalidResource;
            for (unsigned j = 0; j < 3; ++j)
            {
                if (!normalized(light.color[j]) || !std::isfinite(light.position[j]))
                    return ValidationStatus::InvalidResource;
                light.color[j] *= light.intensity;
                // The shader clamps the inverse-square denominator at (1 cm)^2.
                maximum[j] += double(light.color[j]) * (directional ? 1 : 10000);
                if (maximum[j] > std::numeric_limits<float>::max()
                ||  maximum[j]*_frame.storageScale > std::numeric_limits<float>::max())
                    return ValidationStatus::InvalidResource;
            }
            if (directional)
            {
                sun = true;
                for (unsigned j = 0; j < 3; ++j)
                {
                    _frame.toLight[j] = -light.direction[j];
                    _frame.illuminance[j] = light.color[j];
                }
                continue;
            }
            auto* row = _local.data + 3*_local.count++;
            for (unsigned j = 0; j < 3; ++j)
            {
                row[0][j] = light.position[j];
                row[1][j] = light.color[j];
                row[2][j] = spot ? light.direction[j] : 0;
            }
            row[0][3] = light.range;
            row[2][3] = -2; // Outside the cosine domain marks an omnidirectional source.
            if (spot)
            {
                const float inner = light.innerConeAngle, outer = light.outerConeAngle;
                if (!(inner >= 0 && inner < outer && outer <= 1.5707963268f))
                    return ValidationStatus::InvalidResource;
                row[1][3] = std::cos(inner);
                row[2][3] = std::cos(outer);
                if (row[1][3] <= row[2][3])
                    return ValidationStatus::InvalidResource;
            }
        }
        return ValidationStatus::Ok;
    }
}

namespace bgfx::pbr
{
    ValidationStatus createSurface(Context& _ctx, const SurfaceVertex* _data, uint32_t _count, SurfaceRef& _out)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (_ctx.recording)
            return ValidationStatus::InvalidState;
        static_assert(sizeof(SurfaceVertex) == 8*sizeof(float));
        if (!_data || !_count || _count%3 || _count > UINT32_MAX/sizeof(SurfaceVertex))
            return ValidationStatus::InvalidResource;
        for (uint32_t i = 0; i < _count; ++i)
        {
            const auto& v = _data[i];
            if (!(std::abs(detail::inner(v.normal,v.normal)-1) <= 1e-4))
                return ValidationStatus::InvalidResource;
            for (float x : v.position)
                if (!std::isfinite(x))
                    return ValidationStatus::InvalidResource;
            for (float x : v.uv)
                if (!std::isfinite(x))
                    return ValidationStatus::InvalidResource;
        }
        for (uint16_t i = 0; i < detail::kSurfaceSlots; ++i)
        {
            auto& slot = _ctx.surfaces[i];
            if (isValid(slot.vertices) || slot.generation == UINT32_MAX)
                continue;
            VertexLayout layout;
            layout.begin(_ctx.caps.rendererType)
                .add(Attrib::Position,3,AttribType::Float)
                .add(Attrib::Normal,3,AttribType::Float)
                .add(Attrib::TexCoord0,2,AttribType::Float).end();
            if (layout.getStride() != sizeof(SurfaceVertex))
                return ValidationStatus::InvalidResource;
            const auto* mem = bgfx::copy(_data,uint32_t(_count*sizeof(SurfaceVertex)));
            if (!mem)
                return ValidationStatus::AllocationFailed;
            slot.vertices = createVertexBuffer(mem,layout);
            if (!isValid(slot.vertices))
                return ValidationStatus::AllocationFailed;
            slot.count = _count;
            _out = {_ctx.epoch,++slot.generation,i};
            return ValidationStatus::Ok;
        }
        return ValidationStatus::AllocationFailed;
    }

    ValidationStatus destroySurface(Context& _ctx, SurfaceRef _ref)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (_ctx.recording)
            return ValidationStatus::InvalidState;
        auto* slot = detail::surfaceSlot(_ctx,_ref);
        if (!slot)
            return ValidationStatus::StaleHandle;
        bgfx::destroy(slot->vertices);
        slot->vertices = BGFX_INVALID_HANDLE;
        return ValidationStatus::Ok;
    }

    ValidationStatus preflightLighting(Context& _ctx)
    {
        return preflightLighting(_ctx,LightVariant::Directional);
    }

    ValidationStatus preflightLighting(Context& _ctx, LightVariant _variant)
    {
        return detail::preflight(_ctx,false,_variant);
    }

    ValidationStatus preflightEnvironmentLighting(Context& _ctx)
    {
        return preflightEnvironmentLighting(_ctx,LightVariant::Directional);
    }

    ValidationStatus preflightEnvironmentLighting(Context& _ctx, LightVariant _variant)
    {
        return detail::preflight(_ctx,true,_variant);
    }

    ValidationStatus configureLighting(Context& _ctx, ProgramHandle _program, const ReflectanceBasis& _basis)
    {
        return configureLighting(_ctx,_program,_basis,LightVariant::Directional);
    }

    ValidationStatus configureLighting(Context& _ctx, ProgramHandle _program, const ReflectanceBasis& _basis,
                                       LightVariant _variant)
    {
        return detail::configure(_ctx,_program,&_basis,_variant);
    }

    ValidationStatus configureEnvironmentLighting(Context& _ctx, ProgramHandle _program)
    {
        return configureEnvironmentLighting(_ctx,_program,LightVariant::Directional);
    }

    ValidationStatus configureEnvironmentLighting(Context& _ctx, ProgramHandle _program, LightVariant _variant)
    {
        return detail::configure(_ctx,_program,nullptr,_variant);
    }

    static ValidationStatus snapshotLighting(Context& _ctx, const Lighting& _value, bool _explicitList,
                                              const PunctualLight* _lights, uint32_t _count)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (!_ctx.recording || _ctx.lit)
            return ValidationStatus::InvalidState;
        if (!isValid(_ctx.pipeline.program))
            return ValidationStatus::MissingVariant;
        Lighting frame = _value;
        if (frame.mode > LightingMode::LightDiagnostics || frame.scattering > Scattering::Compensated
        ||  (frame.orthographic && !detail::direction(frame.eye))
        ||  !(frame.storageScale > 0) || !std::isfinite(frame.storageScale))
            return ValidationStatus::InvalidResource;
        if ((_explicitList || frame.mode >= LightingMode::Illuminance) && !isValid(_ctx.pipeline.local))
            return ValidationStatus::MissingVariant;
        detail::LocalLights local;
        if (_explicitList)
        {
            const auto status = detail::snapshotLights(frame,local,_lights,_count);
            if (status != ValidationStatus::Ok)
                return status;
        }
        else if (!detail::direction(frame.toLight))
            return ValidationStatus::InvalidResource;
        for (float x : frame.eye)
            if (!std::isfinite(x))
                return ValidationStatus::InvalidResource;
        for (float x : frame.illuminance)
            if (x < 0 || !std::isfinite(x) || !std::isfinite(x*frame.storageScale))
                return ValidationStatus::InvalidResource;
        for (float x : frame.uniformSky)
            if (x < 0 || !std::isfinite(x) || !std::isfinite(x*frame.storageScale))
                return ValidationStatus::InvalidResource;
        const auto status = detail::snapshotEnvironment(_ctx,frame);
        if (status != ValidationStatus::Ok)
            return status;
        _ctx.lighting = frame;
        _ctx.local = local;
        _ctx.lit = true;
        return ValidationStatus::Ok;
    }

    ValidationStatus setLighting(Context& _ctx, const Lighting& _value)
    {
        return snapshotLighting(_ctx,_value,false,nullptr,0);
    }

    ValidationStatus setLighting(Context& _ctx, const Lighting& _value, const PunctualLight* _lights, uint32_t _count)
    {
        return snapshotLighting(_ctx,_value,true,_lights,_count);
    }

    ValidationStatus submitLit(Context& _ctx, Encoder& _encoder, const LitDraw& _draw)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (!_ctx.recording || !_ctx.lit)
            return ValidationStatus::InvalidState;
        const auto* surface = detail::surfaceSlot(_ctx,_draw.surface);
        const auto* material = detail::materialSlot(_ctx,_draw.material);
        if (!surface || !material)
            return ValidationStatus::StaleHandle;
        if (!_draw.count || _draw.count%3 || _draw.first%3
        ||  uint64_t(_draw.first)+_draw.count > surface->count || !detail::modelTransform(_draw.model))
            return ValidationStatus::InvalidResource;

        using P = detail::LightingPipeline;
        const auto& pipe = _ctx.pipeline;
        const auto& m = material->value;
        const auto& f = _ctx.lighting;
        const auto* u = pipe.uniforms;
        const auto map = [&](TextureRef ref)
        {
            return detail::absent(ref) ? pipe.white : _ctx.textures[ref.slot].handle;
        };
        const float factors[] = {m.metallic,m.roughness,float(f.mode),f.storageScale};
        const float eye[] = {f.eye[0],f.eye[1],f.eye[2],f.orthographic ? 0.0f : 1.0f};
        const float light[] = {f.toLight[0],f.toLight[1],f.toLight[2],float(_ctx.local.count)};
        const float lux[] = {f.illuminance[0],f.illuminance[1],f.illuminance[2],0};
        const float sky[] = {f.uniformSky[0],f.uniformSky[1],f.uniformSky[2],
                             f.scattering == Scattering::Compensated ? 1.0f : 0.0f};

        _encoder.setTransform(_draw.model);
        _encoder.setVertexBuffer(0,surface->vertices,_draw.first,_draw.count);
        _encoder.setTexture(0,u[P::Base],map(m.baseColorMap),BGFX_SAMPLER_U_CLAMP | BGFX_SAMPLER_V_CLAMP);
        _encoder.setTexture(1,u[P::Data],map(m.metallicRoughnessMap),BGFX_SAMPLER_U_CLAMP | BGFX_SAMPLER_V_CLAMP);
        constexpr uint32_t point = BGFX_SAMPLER_POINT | BGFX_SAMPLER_U_CLAMP | BGFX_SAMPLER_V_CLAMP;
        if (pipe.packaged)
        {
            // No replacement or retirement is allowed inside a prepared frame.
            const auto& env = _ctx.environments[f.environment.handle.slot].info;
            const auto* t = env.textures;
            _encoder.setTexture(2,u[P::Basis],t[BasisTable],point);
            _encoder.setTexture(3,u[P::Source],t[SourceCube],BGFX_SAMPLER_UVW_CLAMP);
            _encoder.setTexture(4,u[P::Irradiance],t[DiffuseCube],BGFX_SAMPLER_UVW_CLAMP);
            _encoder.setTexture(5,u[P::Specular],t[SpecularCube],BGFX_SAMPLER_UVW_CLAMP);
            _encoder.setTexture(6,u[P::Compact],t[CompactTable],point);
            const float sun[] = {env.axis[0],env.axis[1],env.axis[2],env.sharpness};
            const float peak[] = {env.peak[0],env.peak[1],env.peak[2],f.environment.intensity};
            _encoder.setUniform(u[P::Rotation],f.environment.rotation);
            _encoder.setUniform(u[P::Sun],sun);
            _encoder.setUniform(u[P::Peak],peak);
        }
        else
            _encoder.setTexture(2,u[P::Basis],pipe.table,point);
        _encoder.setUniform(u[P::Paint],m.baseColor);
        _encoder.setUniform(u[P::Material],factors);
        _encoder.setUniform(u[P::Eye],eye);
        _encoder.setUniform(u[P::Light],light);
        _encoder.setUniform(u[P::Lux],lux);
        _encoder.setUniform(u[P::Sky],sky);
        if (isValid(pipe.local))
            _encoder.setUniform(pipe.local,_ctx.local.data,detail::LocalLights::vectors);
        _encoder.setState(BGFX_STATE_WRITE_RGB | BGFX_STATE_WRITE_A | BGFX_STATE_WRITE_Z
                        | BGFX_STATE_DEPTH_TEST_LESS | BGFX_STATE_CULL_CW);
        _encoder.submit(_ctx.scene,pipe.program,0,BGFX_DISCARD_ALL);
        return ValidationStatus::Ok;
    }
}
