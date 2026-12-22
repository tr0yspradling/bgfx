#pragma once

#include "../bgfx_p.h"
#include <bit>

namespace bgfx
{
    Context& getResourceContext();
}

// A shader registers uniforms during creation. Inspect the registry
// before that can change an existing uniform or assert on a type clash.
// A live program also has to expose the expected fragment bindings.
namespace bgfx::pbr::detail
{
    // Include existing assets and resources pending retirement. Allocation
    // can still fail if another API user consumes space after this check.
    bool assetCapacity(const VertexLayout& _layout, uint32_t _textures)
    {
        auto& device = bgfx::getResourceContext();
        BGFX_MUTEX_SCOPE(device.m_resourceApiLock);
        return device.m_vertexBufferHandle.getNumHandles() < BGFX_CONFIG_MAX_VERTEX_BUFFERS
            && device.m_indexBufferHandle.getNumHandles() < BGFX_CONFIG_MAX_INDEX_BUFFERS
            && device.m_textureHandle.getNumHandles() + _textures <= BGFX_CONFIG_MAX_TEXTURES
            && (device.m_layoutHandle.getNumHandles() < BGFX_CONFIG_MAX_VERTEX_LAYOUTS
                || isValid(device.m_vertexLayoutRef.find(_layout.m_hash)));
    }

    bool checkBindings(ProgramHandle _program, const char* const* _names, uint16_t _count,
                       uint16_t _samplerMask, uint16_t _cubeMask, const char* _extra, uint16_t _vectors)
    {
        const auto samplers = uint16_t(std::popcount(_samplerMask));
        const uint16_t total = _count + (_extra ? 1 : 0);
        auto& device = bgfx::getResourceContext();
        BGFX_MUTEX_SCOPE(device.m_resourceApiLock);
        const ShaderRef* fs = nullptr;
        if (isValid(_program) )
        {
            if (!device.m_programHandle.isValid(_program.idx) )
                return false;
            const ProgramRef& pr = device.m_programRef[_program.idx];
            if (pr.m_refCount <= 0 || !isValid(pr.m_fsh) || 0 != device.m_shaderRef[pr.m_vsh.idx].m_num)
                return false;
            fs = &device.m_shaderRef[pr.m_fsh.idx];
            if (fs->m_num != total || fs->m_numSamplers != samplers)
                return false;
        }

        uint16_t missing = 0;
        for (uint16_t ii = 0; ii < total; ++ii)
        {
            const char* name = ii == _count ? _extra : _names[ii];
            const uint16_t length = ii == _count ? _vectors : 1;
            const uint16_t idx = device.m_uniformHashMap.find(bx::hash<bx::HashMurmur2A>(name) );
            if (kInvalidHandle == idx)
            {
                ++missing;
                continue;
            }
            const UniformRef& u = device.m_uniformRef[idx];
            if (0 != bx::strCmp(u.m_name, name) || length != u.m_num || UniformFreq::Draw != u.m_freq
            ||  u.m_type != ((_samplerMask & (1u << ii)) != 0 ? UniformType::Sampler : UniformType::Vec4) )
                return false;
            if (nullptr != fs)
            {
                uint16_t jj = 0;
                while (jj < fs->m_num && fs->m_uniforms[jj].idx != idx)
                    ++jj;
                if (jj == fs->m_num)
                    return false;
                if ((_samplerMask & (1u << ii)) != 0)
                {
                    uint16_t kk = 0;
                    while (kk < samplers && fs->m_samplerUniform[kk] != idx)
                        ++kk;
                    const auto dimension = (_cubeMask & (1u << ii)) != 0
                        ? TextureDimension::DimensionCube : TextureDimension::Dimension2D;
                    if (kk == samplers || dimension != fs->m_samplerDimension[kk])
                        return false;
                }
            }
        }
        return nullptr != fs ? 0 == missing
            : missing + device.m_uniformHandle.getNumHandles() <= BGFX_CONFIG_MAX_UNIFORMS;
    }
} // namespace bgfx::pbr::detail
