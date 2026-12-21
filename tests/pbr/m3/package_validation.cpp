// CPU-only ENV-02 controls. Mutations never change the package on disk.
#include "../m1/mock_device.h"
#include <CommonCrypto/CommonDigest.h>
#include <algorithm>
#include <bit>
#include <fstream>
#include <vector>

using namespace bgfx::pbr;
using Bytes = std::vector<uint8_t>;
constexpr unsigned descriptor(unsigned i) { return 136+60*i; }

static Bytes load(const std::string& path)
{
    std::ifstream stream(path,std::ios::binary|std::ios::ate);
    CHECK(stream && stream.tellg()>0 && stream.tellg()<=20*1024*1024);
    Bytes bytes(size_t(stream.tellg()));
    stream.seekg(0);
    CHECK(stream.read(reinterpret_cast<char*>(bytes.data()),bytes.size()));
    return bytes;
}

static PackageBytes guarded{};
static bool digest(const void* data,uint32_t size,uint8_t* out)
{
    CHECK(data && out);
    CHECK(data!=guarded.data || size<=guarded.size);
    return CC_SHA256(data,size,out)==out;
}

static uint32_t word(const Bytes& bytes,unsigned offset)
{
    uint32_t value;
    CHECK(offset+4<=bytes.size());
    std::memcpy(&value,bytes.data()+offset,4);
    return value;
}

static void writeWord(Bytes& bytes,unsigned offset,uint32_t value)
{
    static_assert(std::endian::native==std::endian::little);
    CHECK(offset+4<=bytes.size());
    std::memcpy(bytes.data()+offset,&value,4);
}

int main(int argc,char** argv)
{
    CHECK(argc==2);
    const std::string prefix=std::string(argv[1])+"/";
    Bytes index=load(prefix+"environment.bin");
    CHECK(index.size()==436);
    EnvironmentPackage package{};
    EnvironmentIdentity trusted{};
    package.index={index.data(),uint32_t(index.size())};
    package.sha256=digest;
    std::memcpy(trusted.key,index.data()+48,32);
    CHECK(digest(index.data(),index.size(),trusted.indexSha256));
    const char* files[]={"source","diffuse","specular","basis","compact"};
    Bytes payloads[5];
    for (unsigned i=0;i<5;++i)
    {
        auto& data=payloads[i];
        data=load(prefix+files[i]+".ktx");
        package.textures[i]={data.data(),uint32_t(data.size())};
    }
    unsigned rejected=0;
    auto check=[&](const char* name,unsigned role,unsigned offset,bool valid=false)
    {
        const auto result=validateEnvironment(package,trusted);
        if (result!=(valid ? ValidationStatus::Ok : ValidationStatus::InvalidResource))
        {
            std::fprintf(stderr,"%s role=%u byte=%u status=%d\n",name,role,offset,int(result));
            std::abort();
        }
        CHECK(!attempts && !copies && !commands && !updates && !uniforms && !buffers);
        CHECK(!deviceQueries && !textures && !framebuffers && !litSubmissions && !stages);
        rejected+=!valid;
    };
    check("original",0,0,true);
    package.sha256=nullptr;
    check("missing hash",0,0);
    package.sha256=[](const void* data,uint32_t size,uint8_t* out)
    {
        digest(data,size,out);
        return false; // Even a fully written digest cannot override failure.
    };
    check("failed hash",0,0);
    package.sha256=digest;
    for (unsigned byte : {0u,31u})
    {
        trusted.key[byte]^=1;
        check("stale key",0,byte);
        trusted.key[byte]^=1;
        trusted.indexSha256[byte]^=1;
        check("stale index digest",0,byte);
        trusted.indexSha256[byte]^=1;
    }

    // For malformed supplied lengths, never ask the hash callback to read
    // beyond a real buffer. A bad length must fail before that point.
    auto lengths=[&](PackageBytes& view,unsigned role)
    {
        auto original=view;
        guarded=original;
        view.data=nullptr;
        check("missing bytes",role,0);
        view=original;
        for (uint32_t n : {0u,63u,64u,67u,original.size-1,original.size+1,UINT32_MAX})
        {
            view.size=n;
            check("wrong length",role,n);
        }
        view=original;
        guarded={};
    };
    lengths(package.index,0);

    // Refresh external identity and payload digests independently to test
    // structural checks even when the bytes have matching hashes.
    auto refresh=[&] { CHECK(digest(index.data(),index.size(),trusted.indexSha256)); };
    auto badIndex=[&](unsigned offset,uint32_t value)
    {
        const auto old=word(index,offset);
        CHECK(value!=old);
        writeWord(index,offset,value);
        refresh();
        check("index field",0,offset);
        writeWord(index,offset,old);
        refresh();
    };
    for (unsigned offset=0;offset<80;offset+=4)
        badIndex(offset,word(index,offset)^1);
    for (unsigned offset=80;offset<136;offset+=4)
        badIndex(offset,std::bit_cast<uint32_t>(NAN));
    for (unsigned offset=80;offset<108;offset+=4)
        badIndex(offset,std::bit_cast<uint32_t>(.5f));
    badIndex(108,std::bit_cast<uint32_t>(2.f));
    for (float k : {4095.f,65537.f})
        badIndex(120,std::bit_cast<uint32_t>(k));
    for (unsigned offset=124;offset<136;offset+=4)
        for (float peak : {-1.f,65505.f})
            badIndex(offset,std::bit_cast<uint32_t>(peak));

    if (word(index,120))
    {
        const Bytes original=index;
        for (unsigned start : {108u,124u})
        {
            std::fill_n(index.begin()+start,12,0);
            refresh();
            check(start==108 ? "zero axis" : "black compact peak",0,start);
            std::copy(original.begin(),original.end(),index.begin());
        }
        std::fill_n(index.begin()+108,28,0);
        refresh();
        check("nonzero compact table without parameters",0,108);
        std::copy(original.begin(),original.end(),index.begin());
        refresh();
    }
    else
    {
        for (unsigned offset=108;offset<136;offset+=4)
            badIndex(offset,std::bit_cast<uint32_t>(offset==120 ? 4096.f : 1.f));
    }

    for (unsigned i=0;i<5;++i)
    {
        auto& data=payloads[i];
        lengths(package.textures[i],i+1);
        const unsigned base=descriptor(i);
        for (unsigned offset=0;offset<28;offset+=4)
            badIndex(base+offset,word(index,base+offset)^1);
        for (unsigned offset : {28u,56u})
            badIndex(base+offset,word(index,base+offset)^0xffffffffu);
        auto rehash=[&]
        {
            CHECK(digest(data.data(),data.size(),index.data()+base+28));
            refresh();
        };
        auto badWord=[&](unsigned offset,uint32_t value)
        {
            const auto old=word(data,offset);
            CHECK(old!=value);
            writeWord(data,offset,value);
            rehash();
            check("payload structure",i+1,offset);
            writeWord(data,offset,old);
        };
        data[68]^=1;
        check("stale payload digest",i+1,68);
        data[68]^=1;
        for (unsigned offset=0;offset<64;offset+=4)
            badWord(offset,word(data,offset)^1);
        unsigned offset=64;
        const unsigned faces=word(data,52);
        for (unsigned level=0;level<word(data,56);++level)
        {
            const auto stride=word(data,offset);
            badWord(offset,stride+4);
            offset+=4+faces*stride;
            CHECK(offset<=data.size());
        }
        CHECK(offset==data.size());
        if (i<3)
        {
            // Probe the final face of the final mip, including opaque alpha.
            for (unsigned invalid : {0x7c00u,0x7e00u,0xbc00u})
                badWord(offset-8,(word(data,offset-8)&0xffff0000u)|invalid);
            badWord(offset-4,word(data,offset-4)&0xffffu);
        }
        else
        {
            for (float invalid : {-1.f,2.f,NAN,INFINITY})
                badWord(offset-4,std::bit_cast<uint32_t>(invalid));
        }
        if (i==4 && !word(index,120))
            badWord(68,std::bit_cast<uint32_t>(.5f));
        rehash();
    }
    auto& basis=payloads[3];
    std::swap_ranges(basis.begin()+68,basis.begin()+72,basis.begin()+72);
    CHECK(digest(basis.data(),basis.size(),index.data()+descriptor(3)+28));
    refresh();
    check("reversed basis channels",4,68);
    std::swap_ranges(basis.begin()+68,basis.begin()+72,basis.begin()+72);
    CHECK(digest(basis.data(),basis.size(),index.data()+descriptor(3)+28));
    refresh();
    for (unsigned i=76;i<basis.size();i+=16)
        std::swap_ranges(basis.begin()+i,basis.begin()+i+4,basis.begin()+i+4);
    CHECK(digest(basis.data(),basis.size(),index.data()+descriptor(3)+28));
    refresh();
    check("reversed basis averages",4,76);
    for (unsigned i=76;i<basis.size();i+=16)
        std::swap_ranges(basis.begin()+i,basis.begin()+i+4,basis.begin()+i+4);
    CHECK(digest(basis.data(),basis.size(),index.data()+descriptor(3)+28));
    refresh();
    const auto original=basis;
    for (bool lost : {true,false})
    {
        for (unsigned x=0;x<256;++x)
        {
            unsigned cell=68+16*(256+x);
            const float a=1.f-0x1p-24f, b=lost ? 0x1p-25f : 0.f;
            for (float value : {a,b,a,b})
            {
                writeWord(basis,cell,std::bit_cast<uint32_t>(value));
                cell+=4;
            }
        }
        CHECK(digest(basis.data(),basis.size(),index.data()+descriptor(3)+28));
        refresh();
        check("mean deficit in float",4,68+16*256,!lost);
    }
    std::copy(original.begin(),original.end(),basis.begin());
    CHECK(digest(basis.data(),basis.size(),index.data()+descriptor(3)+28));
    refresh();
    auto& sky=payloads[0];
    const auto face=word(sky,64);
    bool duplicated=false;
    for (unsigned f=1;f<6;++f)
    {
        auto dst=sky.begin()+68+f*face;
        if (std::equal(sky.begin()+68,sky.begin()+68+face,dst))
            continue;
        Bytes saved(dst,dst+face);
        std::copy_n(sky.begin()+68,face,dst);
        check("duplicate source face",1,68+f*face);
        std::copy(saved.begin(),saved.end(),dst);
        duplicated=true;
        break;
    }
    check("restored",0,0,true);
    std::printf("accepted=3 rejected=%u compact=%s duplicate=%s\n",rejected,
                word(index,120) ? "present" : "absent",duplicated ? "rejected" : "identical faces");
}
