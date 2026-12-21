// Host audit for original test data. Link the pinned image libraries normally.
#include <bimg/decode.h>
#include <bx/allocator.h>
#include <bx/file.h>
#include <cstdio>
#include <fstream>
#include <memory>
#include <vector>

static const char* flag(bool b) { return b ? "true" : "false"; }

static bool writeFile(const char* path, const bimg::ImageContainer& image, bool exr)
{
    bx::Error error;
    bx::FileWriter file;
    if (!bx::open(&file,path,false,&error))
        return false;
    const auto w=image.m_width, h=image.m_height;
    const auto bytes=exr
        ? bimg::imageWriteExr(&file,w,h,w*16,image.m_data,image.m_format,false,bimg::ColorPrimaries::Bt2020,&error)
        : bimg::imageWriteHdr(&file,w,h,w*16,image.m_data,image.m_format,false,&error);
    bx::close(&file);
    return bytes>0 && error.isOk();
}

int main(int argc, char** argv)
{
    if (argc!=3 && argc!=5)
        return 2;
    std::ifstream input(argv[1],std::ios::binary|std::ios::ate);
    const std::streamoff length=input.tellg();
    if (length<=0 || length>128*1024*1024)
        return 3;
    std::vector<char> bytes(static_cast<size_t>(length));
    if (!input.seekg(0).read(bytes.data(),length))
        return 4;
    bx::DefaultAllocator alloc;
    bx::Error error;
    using Image=std::unique_ptr<bimg::ImageContainer,decltype(&bimg::imageFree)>;
    Image image(bimg::imageParse(&alloc,bytes.data(),uint32_t(length),bimg::TextureFormat::Count,&error),bimg::imageFree);
    if (!image || !error.isOk())
        return 5;
    const auto& a=*image;
    using namespace bimg;
    std::printf("{\"width\":%u,\"height\":%u,\"format\":\"%s\",\"transfer\":\"%s\","
                "\"primaries\":\"%s\",\"srgb\":%s,\"cube\":%s,\"layers\":%u,\"levels\":%u,"
                "\"alpha\":%s,\"source\":\"%s\",\"depth\":%u,\"orientation\":%d}\n",
                a.m_width,a.m_height,a.m_format==TextureFormat::RGBA32F ? "rgba32f" : "other",
                a.m_transfer==ColorTransfer::Linear ? "linear" : "other",
                a.m_primaries==ColorPrimaries::Bt709 ? "bt709" :
                a.m_primaries==ColorPrimaries::Bt2020 ? "bt2020" :
                a.m_primaries==ColorPrimaries::Count ? "unknown" : "other",
                flag(a.m_srgb),flag(a.m_cubeMap),unsigned(a.m_numLayers),unsigned(a.m_numMips),flag(a.m_hasAlpha),
                a.m_parser==ImageParser::Exr ? "exr" : a.m_parser==ImageParser::Hdr ? "hdr" : "other",
                a.m_depth,int(a.m_orientation));
    if (a.m_format!=TextureFormat::RGBA32F || a.m_size!=uint64_t(a.m_width)*a.m_height*16)
        return 6;
    std::ofstream file(argv[2],std::ios::binary);
    file.write(static_cast<const char*>(a.m_data),a.m_size);
    file.close();
    if (!file || (argc==5 && (!writeFile(argv[3],a,true) || !writeFile(argv[4],a,false))))
        return 7;
    return 0;
}
