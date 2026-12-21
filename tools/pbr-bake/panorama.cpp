#include "panorama.h"
#include <bimg/decode.h>
#include <bx/allocator.h>
#include <bx/error.h>
#include <bit>
#include <charconv>
#include <cmath>
#include <cstring>
#include <fstream>
#include <limits>
#include <memory>
#include <string_view>

namespace pbr_bake
{
namespace
{
using Bytes = std::string_view;
static_assert(std::endian::native==std::endian::little);

template<typename T>
T read(Bytes data, size_t offset=0)
{
    T v;
    std::memcpy(&v,data.data()+offset,sizeof v);
    return v;
}

bool extent(uint32_t w, uint32_t h)
{
    return h>0 && h<=2048 && w==2*h;
}

// Require a bounded set of attributes. Unknown color or transfer metadata
// must not silently inherit the defaults used by the host decoder.
bool exrLayout(Bytes data, uint32_t& w, uint32_t& h)
{
    if (data.size()<8 || read<uint32_t>(data)!=20000630 || read<uint32_t>(data,4)!=2)
        return false;
    struct Attribute { Bytes name,type; size_t length; Bytes payload={}; };
    Attribute attrs[]={
        {"channels","chlist",0},{"dataWindow","box2i",16},{"displayWindow","box2i",16},
        {"compression","compression",1},{"lineOrder","lineOrder",1},
        {"pixelAspectRatio","float",4},{"screenWindowCenter","v2f",8},
        {"screenWindowWidth","float",4},{"chromaticities","chromaticities",32},
        {"scanlineSHA256","string",64}
    };
    size_t pos=8;
    auto word=[&]() -> Bytes {
        size_t start=pos;
        while (pos<data.size() && pos-start<=31)
            if (!data[pos++])
                return data.substr(start,pos-start-1);
        return {};
    };
    while (pos<data.size() && data[pos])
    {
        Bytes name=word(),type=word();
        if (type.empty() || data.size()-pos<4)
            return false;
        size_t n=read<uint32_t>(data,pos);
        pos+=4;
        if (!n || n>data.size()-pos)
            return false;
        Attribute* field=nullptr;
        for (auto& a:attrs)
            if (a.name==name && a.type==type)
                field=&a;
        if (!field || !field->payload.empty() || (field->length && n!=field->length))
            return false;
        field->payload=data.substr(pos,n);
        pos+=n;
    }
    if (pos==data.size())
        return false;
    ++pos;
    for (int i=0;i<8;++i)
        if (attrs[i].payload.empty())
            return false;
    Bytes channels=attrs[0].payload,window=attrs[1].payload;
    if (window!=attrs[2].payload || read<uint64_t>(window)!=0
        || attrs[3].payload[0] || attrs[4].payload[0] || read<float>(attrs[5].payload)!=1
        || read<uint64_t>(attrs[6].payload)!=0 || read<float>(attrs[7].payload)!=1)
        return false;
    w=read<uint32_t>(window,8)+1;
    h=read<uint32_t>(window,12)+1;
    if (!extent(w,h) || (channels.size()!=55 && channels.size()!=73) || channels.back())
        return false;
    const size_t count=channels.size()/18;
    for (size_t i=0;i<count;++i)
    {
        Bytes c=channels.substr(i*18,18);
        if (c[0]!="ABGR"[4-count+i] || c[1] || read<uint32_t>(c,2)!=2
            || read<uint32_t>(c,6)>1 || read<uint32_t>(c,10)!=1 || read<uint32_t>(c,14)!=1)
            return false;
    }
    Bytes xy=attrs[8].payload;
    if (!xy.empty())
    {
        constexpr float srgb[]={.64f,.33f,.30f,.60f,.15f,.06f,.3127f,.329f};
        for (size_t i=0;i<8;++i)
            if (!(std::abs(read<float>(xy,i*4)-srgb[i])<=1e-5f))
                return false;
    }
    const size_t rowBytes=w*count*4;
    if (data.size()!=pos+h*(16+rowBytes))
        return false;
    for (size_t y=0;y<h;++y)
    {
        const size_t row=pos+h*8+y*(8+rowBytes);
        if (read<uint64_t>(data,pos+y*8)!=row || read<uint32_t>(data,row)!=y
            || read<uint32_t>(data,row+4)!=rowBytes)
            return false;
    }
    return true;
}

// Validate all packet lengths before decoding. Restrict the header to an
// untagged, conventional orientation without exposure or gamma adjustments.
bool hdrLayout(Bytes data, uint32_t& w, uint32_t& h)
{
    auto take=[&](Bytes prefix) {
        if (!data.starts_with(prefix))
            return false;
        data.remove_prefix(prefix.size());
        return true;
    };
    auto number=[&](uint32_t& value) {
        const char* begin=data.data();
        auto r=std::from_chars(begin,begin+data.size(),value);
        if (r.ec!=std::errc() || *begin=='0')
            return false;
        data.remove_prefix(r.ptr-begin);
        return true;
    };
    if (!(take("#?RADIANCE\n") || take("#?RGBE\n"))
        || !take("FORMAT=32-bit_rle_rgbe\n\n-Y ") || !number(h)
        || !take(" +X ") || !number(w) || !take("\n") || !extent(w,h))
        return false;
    if (w<8)
        return data.size()==4*w*h;
    for (unsigned y=0;y<h;++y)
    {
        if (data.size()<4 || data[0]!=2 || data[1]!=2
            || uint8_t(data[2])!=(w>>8) || uint8_t(data[3])!=(w&255))
            return false;
        data.remove_prefix(4);
        for (int channel=0;channel<4;++channel)
        {
            unsigned remaining=w;
            while (remaining)
            {
                if (data.empty())
                    return false;
                unsigned code=uint8_t(data.front());
                unsigned n=code>128 ? code-128 : code;
                unsigned packet=code>128 ? 2 : code+1;
                if (!n || n>remaining || packet>data.size())
                    return false;
                data.remove_prefix(packet);
                remaining-=n;
            }
        }
    }
    return data.empty();
}
}

bool loadPanorama(const char* path, const char* colorSpace, double scale,
                  Panorama& out, std::string& error)
{
    auto fail=[&](const char* reason){ error=reason; return false; };
    if (!colorSpace || Bytes(colorSpace)!="linear-srgb")
        return fail("Declare linear-srgb (BT.709 primaries, D65, linear transfer)");
    if (!(scale>0 && std::isfinite(scale)))
        return fail("Expected a finite positive radiance scale");
    if (!path || !*path)
        return fail("Missing panorama path");
    std::ifstream file(path,std::ios::binary|std::ios::ate);
    const std::streamoff length=file.tellg();
    if (length<=0 || length>129*1024*1024)
        return fail("Unreadable, empty or oversized panorama (129 MiB maximum)");
    std::vector<char> bytes(static_cast<size_t>(length));
    if (!file.seekg(0).read(bytes.data(),length))
        return fail("Could not read full panorama");
    Bytes data(bytes.data(),bytes.size());
    Panorama result;
    const bool exr=data.starts_with("v/1");
    if (exr ? !exrLayout(data,result.width,result.height) : !hdrLayout(data,result.width,result.height))
        return fail("Expected intact 2:1 linear RGB(A) FLOAT scanline EXR or -Y +X RGBE, up to 4096x2048");

    bx::DefaultAllocator allocator;
    bx::Error status;
    using Image=std::unique_ptr<bimg::ImageContainer,decltype(&bimg::imageFree)>;
    Image image(bimg::imageParse(&allocator,data.data(),uint32_t(length),
                                 bimg::TextureFormat::Count,&status),bimg::imageFree);
    const size_t count=result.width*result.height;
    if (!status.isOk() || !image || !image->m_data || image->m_size!=count*16
        || image->m_width!=result.width || image->m_height!=result.height
        || image->m_parser!=(exr ? bimg::ImageParser::Exr : bimg::ImageParser::Hdr)
        || image->m_format!=bimg::TextureFormat::RGBA32F || image->m_srgb
        || image->m_transfer!=bimg::ColorTransfer::Linear
        || image->m_primaries!=(exr ? bimg::ColorPrimaries::Bt709 : bimg::ColorPrimaries::Count)
        || image->m_cubeMap || image->m_depth || image->m_numLayers!=1 || image->m_numMips!=1
        || image->m_orientation!=bimg::Orientation::R0)
        return fail("Unexpected bimg format, dimensions, orientation or color metadata");
    auto src=static_cast<const float*>(image->m_data);
    result.pixels.reserve(count);
    for (size_t i=0;i<count;++i,src+=4)
    {
        if (src[3]!=1)
            return fail("Panorama must be opaque");
        float rgb[3];
        for (unsigned c=0;c<3;++c)
        {
            double v=src[c]*scale;
            if (!(src[c]>=0 && v<=std::numeric_limits<float>::max())
                || (src[c]>0 && float(v)==0))
                return fail("Negative, nonfinite or out-of-range radiance");
            rgb[c]=float(v);
        }
        result.pixels.push_back({rgb[0],rgb[1],rgb[2]});
    }
    out=std::move(result);
    error.clear();
    return true;
}
}
