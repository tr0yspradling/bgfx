#pragma once

#include "environment.inl"
#include <limits>

namespace bgfx::pbr::detail::asset
{
    enum Section : uint32_t
    {
        Vertices = 1, Indices, Primitives, Instances, Materials, Textures, Mips, Pixels, Lights
    };

    constexpr uint32_t kEntries = 65536;
    constexpr uint32_t kMaxTextures = 256;
    constexpr uint32_t kMaxBytes = 256u << 20;
    constexpr uint32_t kStrides[] = {0, 72, 4, 56, 80, 172, 24, 16, 16, 56};
    constexpr uint32_t kLimits[] = {
        0, 1u<<20, 3u<<20, kEntries, kEntries, kEntries, kMaxTextures, 14*kMaxTextures, kMaxBytes/16,
        1+kMaxLocalLights
    };

    struct Table
    {
        const uint8_t* data;
        uint32_t count, size, stride;

        const uint8_t* at(uint32_t _index) const { return data + _index*stride; }
    };

    inline bool fits(uint32_t _first, uint32_t _count, uint32_t _limit)
    {
        return _count && _first < _limit && _count <= _limit-_first;
    }

    inline bool validWrap(uint32_t _wrap)
    {
        return _wrap == 10497 || _wrap == 33071 || _wrap == 33648;
    }

    inline bool validSampler(const AssetBinding& _b)
    {
        return _b.uv <= 1 && validWrap(_b.wrapS) && validWrap(_b.wrapT)
            && (_b.magFilter == 9728 || _b.magFilter == 9729)
            && (_b.minFilter == 9728 || _b.minFilter == 9729
                || (_b.minFilter >= 9984 && _b.minFilter <= 9987));
    }

    inline void extend(AssetBounds& _box, const AssetBounds& _other)
    {
        for (unsigned j = 0; j < 3; ++j)
        {
            _box.minimum[j] = std::fmin(_box.minimum[j], _other.minimum[j]);
            _box.maximum[j] = std::fmax(_box.maximum[j], _other.maximum[j]);
        }
    }

    struct Mesh
    {
        uint32_t first, count;
        AssetBounds bounds;
    };

    struct Reader
    {
        Table sections[Lights+1]{};

        // The offline writer emits a 64-byte header followed by one 64-byte
        // record for each section. The second half of each record is for
        // offline provenance. The runtime consumes only the layout.
        bool directory(PackageBytes _package)
        {
            const auto [data, size] = _package;
            if (!data || size < 64 || size > kMaxBytes || std::memcmp(data,"PBRASSET",8))
                return false;
            const auto schema = littleWord(data+8);
            const uint32_t last = schema == 2 ? Lights : Pixels;
            uint32_t cursor = 64 * (1 + last);
            if ((schema != 1 && schema != 2) || size < cursor || littleWord(data+12) != size || littleWord(data+16) != last
            || littleWord(data+20) >= kEntries || !sameWords(data+24,kEnvironmentVersions))
                return false;

            for (uint32_t i = Vertices; i <= last; ++i)
            {
                const uint8_t* p = data+64*i;
                const uint32_t bytes = littleWord(p+16), count = littleWord(p+20);
                if (littleWord(p) != i || littleWord(p+4) != 1 || littleWord(p+8) != 1
                || littleWord(p+12) != cursor || littleWord(p+24) != kStrides[i]
                || bytes > size-cursor || uint64_t(count)*kStrides[i] != bytes
                || count > kLimits[i] || ((i <= Materials || i == Lights) && !count))
                    return false;

                sections[i] = {data+cursor, count, bytes, kStrides[i]};
                cursor += bytes;
            }
            return cursor == size;
        }

        bool lights(AssetStorage& _out) const
        {
            const Table& records = sections[Lights];
            uint32_t suns = 0, locals = 0;
            for (uint32_t i = 0; i < records.count; ++i)
            {
                const uint8_t* p = records.at(i);
                auto& light = _out.lights[i];
                light.type = PunctualLight::Type(littleWord(p));
                if (light.type > PunctualLight::Type::Spot)
                    return false;
                if (light.type == PunctualLight::Type::Directional)
                    ++suns;
                else
                    ++locals;
                for (unsigned j = 0; j < 3; ++j)
                {
                    light.position[j] = littleFloat(p+4+4*j);
                    light.direction[j] = littleFloat(p+16+4*j);
                    light.color[j] = littleFloat(p+28+4*j);
                }
                light.intensity = littleFloat(p+40);
                light.range = littleFloat(p+44);
                light.innerConeAngle = littleFloat(p+48);
                light.outerConeAngle = littleFloat(p+52);
            }
            _out.info.lightCount = records.count;
            _out.info.lights = records.count ? _out.lights : nullptr;
            return suns <= 1 && locals <= kMaxLocalLights;
        }

        bool textures(AssetStorage& _out)
        {
            const Table& levels = sections[Mips];
            const Table& pixels = sections[Pixels];
            uint32_t mip = 0, offset = 0;
            for (uint32_t i = 0; i < _out.info.textureCount; ++i)
            {
                const uint8_t* p = sections[Textures].at(i);
                AssetTexture& t = _out.textures[i];
                t.image = littleWord(p);
                const uint32_t role = littleWord(p+4);
                t.width = littleWord(p+8);
                t.height = littleWord(p+12);
                t.levels = littleWord(p+20);
                if (t.image >= kEntries || role > 2 || !t.width || !t.height || t.width > 8192 || t.height > 8192
                || littleWord(p+16) != mip || !fits(mip,t.levels,levels.count)
                || t.levels != uint32_t(std::bit_width(t.width > t.height ? t.width : t.height)))
                    return false;
                t.role = AssetTexture::Role(role);
                uint32_t w = t.width, h = t.height;
                for (uint32_t j = 0; j < t.levels; ++j, ++mip)
                {
                    const uint8_t* m = levels.at(mip);
                    const uint32_t bytes = w*h*16; // Each axis is at most 8192.
                    if (littleWord(m) != w || littleWord(m+4) != h
                    || littleWord(m+8) != offset || littleWord(m+12) != bytes || bytes > pixels.size-offset)
                        return false;
                    offset += bytes;
                    w = w > 1 ? w/2 : 1;
                    h = h > 1 ? h/2 : 1;
                }
            }
            if (mip != levels.count)
                return false;
            return offset == pixels.size;
        }

        bool materials(AssetStorage& _out)
        {
            using Role = AssetTexture::Role;
            constexpr Role roles[] = {Role::Color, Role::Data, Role::Data, Role::Normal, Role::Color};
            bool referenced[kMaxTextures]{};
            for (uint32_t i = 0; i < _out.info.materialCount; ++i)
            {
                auto& m = _out.materials[i];
                const uint8_t* p = sections[Materials].at(i);
                for (unsigned j = 0; j < 4; ++j)
                    m.baseColor[j] = littleFloat(p+4*j);
                m.metallic = littleFloat(p+16);
                m.roughness = littleFloat(p+20);
                m.occlusionStrength = littleFloat(p+24);
                m.normalScale = littleFloat(p+28);
                for (unsigned j = 0; j < 3; ++j)
                {
                    m.emissive[j] = littleFloat(p+32+4*j);
                    if (!normalized(m.emissive[j]))
                        return false;
                }
                m.alphaCutoff = littleFloat(p+44);
                const uint32_t mask = littleWord(p+48);
                if (!channels(m.baseColor) || !normalized(m.metallic) || !normalized(m.roughness)
                || !normalized(m.occlusionStrength) || !std::isfinite(m.normalScale)
                || !std::isfinite(m.alphaCutoff) || m.alphaCutoff < 0 || mask > 1)
                    return false;
                m.masked = mask != 0;
                for (unsigned j = 0; j < AssetMaterial::Count; ++j)
                {
                    const uint8_t* b = p+52+24*j;
                    auto& map = m.maps[j];
                    map = {littleWord(b),littleWord(b+4),littleWord(b+8),littleWord(b+12),littleWord(b+16),littleWord(b+20)};
                    if (!validSampler(map))
                        return false;
                    if (map.texture == UINT32_MAX)
                        continue;
                    if (map.texture >= _out.info.textureCount || _out.textures[map.texture].role != roles[j])
                        return false;
                    referenced[map.texture] = true;
                }
            }
            for (uint32_t i = 0; i < _out.info.textureCount; ++i)
                if (!referenced[i])
                    return false;
            return true;
        }

        bool primitives(AssetStorage& _out, Mesh* _meshes, uint32_t& _meshCount)
        {
            const auto& info = _out.info;
            uint32_t vertex = 0, index = 0;
            for (uint32_t i = 0; i < info.primitiveCount; ++i)
            {
                const uint8_t* p = sections[Primitives].at(i);
                auto& part = _out.primitives[i];
                part = {littleWord(p), littleWord(p+4), littleWord(p+8), littleWord(p+12),
                        littleWord(p+16), littleWord(p+20), littleWord(p+24), littleWord(p+28), {}};
                if (part.material >= info.materialCount || part.flags & ~127u
                || part.firstVertex != vertex || !fits(vertex,part.vertexCount,info.vertexCount)
                || part.firstIndex != index || part.indexCount%3 || !fits(index,part.indexCount,info.indexCount))
                    return false;
                const auto& material = info.materials[part.material];
                const bool tangent = part.flags & AssetPrimitive::Tangent;
                const bool generated = part.flags & AssetPrimitive::GeneratedTangent;
                if ((material.maps[AssetMaterial::Normal].texture != UINT32_MAX && !tangent)
                || (generated && (!tangent || material.maps[AssetMaterial::Normal].texture == UINT32_MAX))
                || (tangent && !generated && (part.flags & AssetPrimitive::GeneratedNormal)))
                    return false;
                for (const auto& map : material.maps)
                    if (map.texture != UINT32_MAX && !(part.flags & (map.uv ? AssetPrimitive::UV1 : AssetPrimitive::UV0)))
                        return false;
                for (unsigned j = 0; j < 3; ++j)
                {
                    part.bounds.minimum[j] = littleFloat(p+32+4*j);
                    part.bounds.maximum[j] = littleFloat(p+44+4*j);
                }
                for (uint32_t j = 0; j < part.indexCount; ++j)
                    if (littleWord(sections[Indices].at(index+j)) >= part.vertexCount)
                        return false;
                if (!part.primitive)
                {
                    if (part.mesh != _meshCount)
                        return false;
                    _meshes[_meshCount++] = {i, 1, part.bounds};
                }
                else
                {
                    if (!_meshCount || part.mesh != _meshCount-1 || part.primitive != _meshes[part.mesh].count)
                        return false;
                    Mesh& mesh = _meshes[part.mesh];
                    ++mesh.count;
                    extend(mesh.bounds, part.bounds);
                }
                vertex += part.vertexCount;
                index += part.indexCount;
            }
            return vertex == info.vertexCount && index == info.indexCount;
        }

        static bool transform(AssetInstance& _item, const AssetBounds& _local)
        {
            const float* m = _item.world;
            if (m[3] || m[7] || m[11] || m[15] != 1)
                return false;
            double determinant = 0;
            for (unsigned i = 0; i < 3; ++i)
            {
                const unsigned j = (i+1)%3, k = (j+1)%3;
                determinant += m[i]*(double(m[4+j])*m[8+k]-double(m[4+k])*m[8+j]);
            }
            const double scale = std::sqrt(inner(m,m)*inner(m+4,m+4)*inner(m+8,m+8));
            if (std::abs(determinant) <= 32*std::numeric_limits<double>::epsilon()*scale)
                return false;
            _item.parity = determinant < 0 ? -1 : 1;
            // Bound each row of the affine transform. Round both endpoints
            // outwards so a float conversion cannot shrink the box.
            constexpr float limit = std::numeric_limits<float>::max();
            for (unsigned i = 0; i < 3; ++i)
            {
                double lo = m[12+i], hi = lo;
                for (unsigned j = 0; j < 3; ++j)
                {
                    const double a = double(m[i+4*j])*_local.minimum[j];
                    const double b = double(m[i+4*j])*_local.maximum[j];
                    lo += a < b ? a : b;
                    hi += a < b ? b : a;
                }
                if (lo < -limit || hi > limit)
                    return false;
                _item.bounds.minimum[i] = float(lo) > lo ? std::nextafter(float(lo),-limit) : float(lo);
                _item.bounds.maximum[i] = float(hi) < hi ? std::nextafter(float(hi), limit) : float(hi);
            }
            return true;
        }

        bool instances(AssetStorage& _out, const Mesh* _meshes, uint32_t _meshCount)
        {
            uint32_t nodes[kEntries/32]{};
            for (uint32_t i = 0; i < _out.info.instanceCount; ++i)
            {
                const uint8_t* p = sections[Instances].at(i);
                auto& item = _out.instances[i];
                item.node = littleWord(p);
                item.mesh = littleWord(p+4);
                item.firstPrimitive = littleWord(p+8);
                item.primitiveCount = littleWord(p+12);
                const uint32_t bit = 1u << (item.node%32);
                if (item.node >= kEntries || (nodes[item.node/32] & bit) || item.mesh >= _meshCount
                || item.firstPrimitive != _meshes[item.mesh].first || item.primitiveCount != _meshes[item.mesh].count)
                    return false;
                nodes[item.node/32] |= bit;
                for (unsigned j = 0; j < 16; ++j)
                {
                    item.world[j] = littleFloat(p+16+4*j);
                    if (!std::isfinite(item.world[j]))
                        return false;
                }
                if (!transform(item, _meshes[item.mesh].bounds))
                    return false;
                if (i == 0)
                    _out.info.bounds = item.bounds;
                else
                    extend(_out.info.bounds, item.bounds);
            }
            return true;
        }

        ValidationStatus read(PackageBytes _package, AssetStorage& _out)
        {
            if (!directory(_package))
                return ValidationStatus::InvalidResource;
            auto& info = _out.info;
            info.scene = littleWord(_package.data+20);
            info.vertexCount = sections[Vertices].count;
            info.indexCount = sections[Indices].count;
            info.primitiveCount = sections[Primitives].count;
            info.instanceCount = sections[Instances].count;
            info.materialCount = sections[Materials].count;
            info.textureCount = sections[Textures].count;
            _out.primitives.reset(new (std::nothrow) AssetPrimitive[info.primitiveCount]);
            _out.instances.reset(new (std::nothrow) AssetInstance[info.instanceCount]);
            _out.materials.reset(new (std::nothrow) AssetMaterial[info.materialCount]);
            if (info.textureCount)
                _out.textures.reset(new (std::nothrow) AssetTexture[info.textureCount]);
            std::unique_ptr<Mesh[]> meshes(new (std::nothrow) Mesh[info.primitiveCount]);
            if (!_out.primitives || !_out.instances || !_out.materials || (info.textureCount && !_out.textures) || !meshes)
                return ValidationStatus::AllocationFailed;
            info.primitives = _out.primitives.get();
            info.instances = _out.instances.get();
            info.materials = _out.materials.get();
            info.textures = _out.textures.get();
            uint32_t meshCount = 0;
            return lights(_out) && textures(_out) && materials(_out) && primitives(_out,meshes.get(),meshCount)
                && instances(_out,meshes.get(),meshCount) ? ValidationStatus::Ok : ValidationStatus::InvalidResource;
        }
    };
}
