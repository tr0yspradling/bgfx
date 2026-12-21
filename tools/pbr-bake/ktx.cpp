// https://registry.khronos.org/KTX/specs/1.0/ktxspec.v1.html
#include "ktx.h"
#include <bit>
#include <limits>

namespace pbr_bake
{
    namespace
    {
        static_assert(std::numeric_limits<float>::is_iec559 && sizeof(float)==4);
        using Bytes=std::vector<uint8_t>;

        void put16(Bytes& bytes,uint16_t value)
        {
            bytes.push_back(uint8_t(value));
            bytes.push_back(uint8_t(value>>8));
        }

        void put32(Bytes& bytes,uint32_t value)
        {
            put16(bytes,uint16_t(value));
            put16(bytes,uint16_t(value>>16));
        }

        // Each row is already 4-byte aligned. No arrays or key/value metadata.
        void header(Bytes& bytes,unsigned width,unsigned height,unsigned levels,bool cube,bool red)
        {
            constexpr uint32_t rgba=0x1908, r=0x1903, halfFloat=0x140b, fp32=0x1406;
            constexpr uint32_t rgba16f=0x881a, rgba32f=0x8814, r32f=0x822e;
            constexpr uint8_t magic[]={0xab,'K','T','X',' ','1','1',0xbb,13,10,26,10};
            bytes.insert(bytes.end(),std::begin(magic),std::end(magic));
            put32(bytes,0x04030201);
            put32(bytes,cube ? halfFloat : fp32);
            put32(bytes,cube ? 2 : 4);
            put32(bytes,red ? r : rgba);
            put32(bytes,cube ? rgba16f : red ? r32f : rgba32f);
            put32(bytes,red ? r : rgba);
            put32(bytes,width);
            put32(bytes,height);
            put32(bytes,0);
            put32(bytes,0);
            put32(bytes,cube ? 6 : 1);
            put32(bytes,levels);
            put32(bytes,0);
        }

        bool half(Bytes& bytes,float value)
        {
            // The smallest positive binary16 value is 2^-24. Its midpoint
            // with zero rounds to zero (even), silently losing a nonzero channel.
            if (value==0)
            {
                put16(bytes,uint16_t(std::bit_cast<uint32_t>(value)>>16));
                return true;
            }
            if (!(value>0x1p-25f && value<=65504.f))
                return false;

            // Retain the implicit bit during rounding. Normal numbers discard
            // 13 bits, subnormals discard more to keep a fixed 2^-24 spacing.
            // Adding the rounded significand also carries into the next exponent.
            const uint32_t bits=std::bit_cast<uint32_t>(value);
            const unsigned exp=bits>>23;
            const unsigned shift=exp<113 ? 126-exp : 13;
            const unsigned mantissa=0x800000 | (bits&0x7fffff);
            const unsigned remainder=mantissa&((1u<<shift)-1);
            const unsigned midpoint=1u<<(shift-1);
            unsigned result=(exp<113 ? 0 : (exp-113)<<10)+(mantissa>>shift);
            if (remainder>midpoint || (remainder==midpoint && (result&1)))
                ++result;
            put16(bytes,uint16_t(result));
            return true;
        }
    }

    bool encodeCube(std::span<const CubeLevel> levels,Bytes& out,std::string& reason)
    {
        if (levels.empty() || levels[0].size>2048 || !std::has_single_bit(levels[0].size))
        {
            reason="expected a power-of-two cube edge in [1,2048]";
            return false;
        }
        unsigned edge=levels[0].size;
        size_t size=64;
        for (const auto& level : levels)
        {
            if (!edge || level.size!=edge || level.pixels.size()!=6*edge*edge)
            {
                reason="expected six complete faces at each successive cube size";
                return false;
            }
            size+=4+level.pixels.size()*8;
            edge/=2;
        }
        Bytes bytes;
        bytes.reserve(size);
        header(bytes,levels[0].size,levels[0].size,unsigned(levels.size()),true,false);
        for (const auto& level : levels)
        {
            put32(bytes,level.size*level.size*8); // Non-array cubemap imageSize is per face.
            for (Pixel p : level.pixels)
            {
                if (!half(bytes,p.r) || !half(bytes,p.g) || !half(bytes,p.b))
                {
                    reason="expected zero or linear radiance in (2^-25,65504] for RGBA16F";
                    return false;
                }
                put16(bytes,0x3c00); // opaque
            }
        }
        out.swap(bytes);
        reason.clear();
        return true;
    }

    bool encodeTable(unsigned width,unsigned height,unsigned channels,std::span<const float> values,
                     Bytes& out,std::string& reason)
    {
        if (!width || !height || width>2048 || height>2048 || (channels!=1 && channels!=4)
            || values.size()!=width*height*channels)
        {
            reason="expected a complete R or RGBA table with dimensions in [1,2048]";
            return false;
        }
        Bytes bytes;
        bytes.reserve(68+values.size_bytes());
        header(bytes,width,height,1,false,channels==1);
        put32(bytes,uint32_t(values.size_bytes()));
        for (float value : values)
        {
            if (!std::isfinite(value) || value<0)
            {
                reason="expected finite nonnegative lookup values";
                return false;
            }
            put32(bytes,std::bit_cast<uint32_t>(value));
        }
        out.swap(bytes);
        reason.clear();
        return true;
    }
}
