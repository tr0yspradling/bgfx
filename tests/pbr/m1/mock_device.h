#pragma once

// CPU-only lifecycle fixture. Link with the enabled pbr.cpp alone, never with bgfx.
#include <bgfx/pbr.h>
#include <cstdio>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <initializer_list>

#define CHECK(expr) do { if (!(expr)) { std::fprintf(stderr, "line %d: %s\n", __LINE__, #expr); std::abort(); } } while (false)

namespace
{
    const bgfx::Caps* deviceCaps;
    unsigned deviceQueries, failTextureAt, failCopyAt;
    unsigned textures, framebuffers, attempts, copies, updates, commands;
    unsigned uniforms, buffers, litSubmissions, stages;
    // A copy is consumed by exactly one buffer creation or mip update.
    bool traceUploads, pendingCopy;
    unsigned indices;
    void (*observeCopy)(const void*, uint32_t);
    bgfx::TextureHandle lastBasis = BGFX_INVALID_HANDLE, lastWhite = BGFX_INVALID_HANDLE;
    bool live[256];
    uint16_t skyUniform, rotationUniform, sunUniform, peakUniform, localUniform;
    float lastLocal[96];
    bgfx::TextureHandle boundTextures[7]{};
    float lastRotation[4], lastSun[4], lastPeak[4];
    float lastSky[4];
    bgfx::TextureFormat::Enum observedFormat[256]{};
    uint64_t expectedUploadFlags = BGFX_TEXTURE_NONE;
    uint16_t serial;
    enum class Fault { None, Color, Depth, InvalidPair, Framebuffer, Upload, Basis, Uniform, Copy, Vertex, Conflict, FloatColor, UnsupportedTexture };
    Fault fault;

    bool environmentBindings()
    {
        const unsigned core = uniforms - unsigned(live[localUniform]);
        CHECK(core == 9 || core == 16);
        return core == 16;
    }
}

namespace bgfx
{
    const Caps* getCaps() { ++deviceQueries; return deviceCaps; }
    const Memory* copy(const void* data, uint32_t size)
    {
        if (fault == Fault::Copy || copies+1 == failCopyAt)
            return nullptr;
        static uint8_t pixels[16777304];
        static Memory memory{pixels, 0};
        if (traceUploads)
        {
            CHECK(!pendingCopy && data && size && size <= sizeof(pixels));
            pendingCopy = true;
            if (observeCopy)
                observeCopy(data, size);
        }
        else
            CHECK(size == 4 || size == 256*256*16 || size == 3*32 || size == sizeof(pixels)
                  || size == 49220 || size == 4194140 || size == 1048644 || size == 262212);
        memory.size = size;
        std::memcpy(pixels, data, size);
        ++copies;
        return &memory;
    }
    void updateTexture2D(TextureHandle h, uint16_t, uint8_t, uint16_t, uint16_t, uint16_t w,
                         uint16_t height, const Memory* mem, uint16_t)
    {
        CHECK(live[h.idx]);
        if (traceUploads)
        {
            CHECK(observedFormat[h.idx] == TextureFormat::RGBA32F && pendingCopy);
            CHECK(mem->size == uint32_t(w)*height*16);
            pendingCopy = false;
        }
        else if (w == 256)
        {
            CHECK(height == 256 && mem->size == 256*256*16);
            lastBasis = h;
        }
        else
        {
            CHECK(w == 1 && height == 1 && mem->size == 4);
            if (uniforms)
            {
                CHECK(mem->data[0] == 255 && mem->data[3] == 255);
                lastWhite = h;
            }
            else
                CHECK(mem->data[0] == 127);
        }
        ++updates;
    }
    void Encoder::setVertexBuffer(uint8_t stream, const TransientVertexBuffer*, uint32_t first,
                                  uint32_t count, VertexLayoutHandle)
    {
        CHECK(!stream && first == 1 && count == 3);
        ++commands;
    }
    void Encoder::setTexture(uint8_t stage, UniformHandle sampler, TextureHandle texture, uint32_t flags)
    {
        if (uniforms)
        {
            const bool environment = environmentBindings();
            CHECK(stage < (environment ? 7 : 3) && live[sampler.idx] && live[texture.idx]);
            if (stage < 2 || !environment)
                CHECK(texture.idx == (stage == 2 ? lastBasis.idx : lastWhite.idx));
            if (stage == 2 || stage == 6)
                CHECK(flags == (BGFX_SAMPLER_POINT | BGFX_SAMPLER_U_CLAMP | BGFX_SAMPLER_V_CLAMP));
            if (stage >= 3 && stage <= 5)
                CHECK(flags == BGFX_SAMPLER_UVW_CLAMP);
            boundTextures[stage] = texture;
            stages |= 1 << stage;
        }
        else
        {
            CHECK(!stage && sampler.idx == 2 && texture.idx == 600);
            CHECK(flags == (BGFX_SAMPLER_POINT | BGFX_SAMPLER_U_CLAMP | BGFX_SAMPLER_V_CLAMP));
        }
        ++commands;
    }
    void Encoder::setState(uint64_t state, uint32_t)
    {
        CHECK(state == (uniforms ? BGFX_STATE_WRITE_RGB | BGFX_STATE_WRITE_A | BGFX_STATE_WRITE_Z
            | BGFX_STATE_DEPTH_TEST_LESS | BGFX_STATE_CULL_CW : BGFX_STATE_WRITE_RGB));
        ++commands;
    }
    void Encoder::submit(ViewId id, ProgramHandle program, uint32_t, uint8_t flags)
    {
        CHECK(id == 9 && flags == BGFX_DISCARD_ALL);
        if (uniforms)
        {
            if (environmentBindings())
                CHECK(program.idx == 5 && stages == 127 && commands >= 19);
            else
                CHECK(program.idx == 4 && stages == 7 && commands >= 11);
            stages = 0;
            ++litSubmissions;
        }
        else
            CHECK(program.idx == 1 && commands == 3);
        ++commands;
    }
    bool isTextureValid(uint16_t, bool, uint16_t, TextureFormat::Enum, uint64_t)
    {
        ++deviceQueries;
        return fault != Fault::UnsupportedTexture;
    }
    TextureHandle createTexture(const Memory* mem, uint64_t flags, uint8_t skip, TextureInfo*)
    {
        ++attempts;
        CHECK(mem && mem->size >= 68 && mem->data[0] == 0xab && !skip && flags == BGFX_TEXTURE_NONE);
        if (attempts == failTextureAt)
            return BGFX_INVALID_HANDLE;
        CHECK(serial < 255);
        ++textures;
        live[++serial] = true;
        return {serial};
    }
    TextureHandle createTexture2D(uint16_t, uint16_t, bool, uint16_t, TextureFormat::Enum format,
                                  uint64_t flags, const Memory* mem, uint64_t)
    {
        ++attempts;
        CHECK(!mem);
        if (format == TextureFormat::RGBA32F && flags == BGFX_TEXTURE_NONE)
        {
            if (fault == Fault::Basis)
                return BGFX_INVALID_HANDLE;
        }
        else
            CHECK(flags == (format == TextureFormat::RGBA8 ? expectedUploadFlags : BGFX_TEXTURE_RT));
        if ((format == TextureFormat::RGBA16F && fault == Fault::Color)
        ||  (format == TextureFormat::RGBA32F && fault == Fault::FloatColor)
        ||  (format == TextureFormat::D24S8 && fault == Fault::Depth)
        ||  (format == TextureFormat::RGBA8 && fault == Fault::Upload))
            return BGFX_INVALID_HANDLE;
        CHECK(serial < 255);
        ++textures;
        live[++serial] = true;
        observedFormat[serial] = format;
        return {serial};
    }

    void destroy(TextureHandle h)
    {
        CHECK(h.idx < 256 && live[h.idx]);
        live[h.idx] = false;
        --textures;
    }

    constexpr const char* expectedNames[] = {"s_pbrBase","s_pbrData","s_pbrBasis","u_pbrPaint",
        "u_pbrMaterial","u_pbrEye","u_pbrLight","u_pbrLux","u_pbrSky",
        "s_pbrSource","s_pbrIrradiance","s_pbrSpecular","s_pbrCompact","u_pbrRotation","u_pbrSun","u_pbrPeak"};
    namespace pbr::detail
    {
        bool assetCapacity(const VertexLayout& layout, uint32_t count)
        {
            CHECK(traceUploads && layout.getStride() == 72);
            return count + textures <= deviceCaps->limits.maxTextures
                && buffers < deviceCaps->limits.maxVertexBuffers && indices < deviceCaps->limits.maxIndexBuffers;
        }

        bool checkBindings(ProgramHandle h, const char* const* names, uint16_t count,
                           uint16_t samplers, uint16_t cubes, const char* extra, uint16_t vectors)
        {
            CHECK(!extra || (!std::strcmp(extra,"u_pbrLocal") && vectors == 24));
            CHECK((count == 9 && samplers == 7 && !cubes)
               || (count == 16 && samplers == (7 | (15 << 9)) && cubes == (7 << 9)));
            if (isValid(h) && (count == 16) != (h.idx == 5))
                return false;
            for (unsigned i = 0; i < count; ++i)
                CHECK(!std::strcmp(expectedNames[i],names[i]));
            return h.idx != 7 && fault != Fault::Conflict;
        }
    }

    UniformHandle createUniform(const char* name, UniformType::Enum type, uint16_t n)
    {
        if (!std::strcmp(name,"u_pbrLocal"))
        {
            CHECK(n == 24 && type == UniformType::Vec4);
            ++uniforms;
            localUniform = ++serial;
            live[serial] = true;
            return {serial};
        }
        unsigned index = 0;
        while (index < 16 && std::strcmp(expectedNames[index],name))
            ++index;
        CHECK(n == 1 && index < 16);
        CHECK(type == (index < 3 || (index >= 9 && index < 13) ? UniformType::Sampler : UniformType::Vec4));
        if (fault == Fault::Uniform && (uniforms % 3) == 2)
            return BGFX_INVALID_HANDLE;
        if (!std::strcmp(name,"u_pbrSky"))
            skyUniform = serial+1;
        if (index == 13) rotationUniform = serial+1;
        if (index == 14) sunUniform = serial+1;
        if (index == 15) peakUniform = serial+1;
        ++uniforms;
        live[++serial] = true;
        return {serial};
    }
    void destroy(UniformHandle handle)
    {
        CHECK(handle.idx < 256 && live[handle.idx] && uniforms);
        live[handle.idx] = false;
        --uniforms;
    }
    VertexLayout::VertexLayout() {}
    VertexLayout& VertexLayout::begin(RendererType::Enum) { m_stride = 0; return *this; }
    VertexLayout& VertexLayout::add(Attrib::Enum, uint8_t n, AttribType::Enum type, bool, bool)
    {
        CHECK(type == AttribType::Float);
        m_stride += 4*n;
        return *this;
    }
    void VertexLayout::end() { CHECK(m_stride == (traceUploads ? 72 : 32)); }
    IndexBufferHandle createIndexBuffer(const Memory* mem, uint16_t flags)
    {
        CHECK(traceUploads && pendingCopy && mem->size % 12 == 0 && flags == BGFX_BUFFER_INDEX32);
        pendingCopy = false;
        CHECK(serial < 255);
        ++indices;
        live[++serial] = true;
        return {serial};
    }
    void destroy(IndexBufferHandle ib)
    {
        CHECK(ib.idx < 256 && live[ib.idx] && indices);
        live[ib.idx] = false;
        --indices;
    }
    VertexBufferHandle createVertexBuffer(const Memory* mem, const VertexLayout& layout, uint16_t)
    {
        if (traceUploads)
        {
            CHECK(pendingCopy && mem->size % 72 == 0 && layout.getStride() == 72);
            pendingCopy = false;
        }
        else
            CHECK(mem->size == 96 && layout.getStride() == 32);
        if (fault == Fault::Vertex)
            return BGFX_INVALID_HANDLE;
        CHECK(serial < 255);
        ++buffers;
        live[++serial] = true;
        return {serial};
    }
    void destroy(VertexBufferHandle vb)
    {
        CHECK(vb.idx < 256 && live[vb.idx] && buffers);
        live[vb.idx] = false;
        --buffers;
    }
    void Encoder::setUniform(UniformHandle h, const void* values, uint16_t n)
    {
        CHECK(live[h.idx] && n == (h.idx == localUniform ? 24 : 1));
        if (h.idx == localUniform) std::memcpy(lastLocal,values,sizeof(lastLocal));
        if (h.idx == rotationUniform) std::memcpy(lastRotation,values,sizeof(lastRotation));
        if (h.idx == sunUniform) std::memcpy(lastSun,values,sizeof(lastSun));
        if (h.idx == peakUniform) std::memcpy(lastPeak,values,sizeof(lastPeak));
        if (h.idx == skyUniform)
            std::memcpy(lastSky, values, sizeof(lastSky));
        for (unsigned i=0;i<4u*n;++i)
            CHECK(std::isfinite(static_cast<const float*>(values)[i]));
        ++commands;
    }
    uint32_t Encoder::setTransform(const void* matrix, uint16_t n)
    {
        CHECK(n == 1 && static_cast<const float*>(matrix)[15] == 1);
        ++commands;
        return 1;
    }
    void Encoder::setVertexBuffer(uint8_t stream, VertexBufferHandle h, uint32_t first, uint32_t n,
                                  VertexLayoutHandle)
    {
        CHECK(!stream && live[h.idx] && !first && n == 3);
        ++commands;
    }

    void Attachment::init(TextureHandle h, Access::Enum, uint16_t, uint16_t, uint16_t, uint8_t)
    {
        handle = h;
    }
    bool isFrameBufferValid(uint8_t n, const Attachment* pair)
    {
        CHECK(n == 2 && pair[0].handle.idx != pair[1].handle.idx);
        return fault != Fault::InvalidPair;
    }
    FrameBufferHandle createFrameBuffer(uint8_t, const Attachment*, bool own)
    {
        CHECK(!own);
        if (fault == Fault::Framebuffer)
            return BGFX_INVALID_HANDLE;
        ++framebuffers;
        live[++serial] = true;
        return {serial};
    }
    void destroy(FrameBufferHandle fb)
    {
        CHECK(fb.idx < 256 && live[fb.idx]);
        live[fb.idx] = false;
        --framebuffers;
    }
}
