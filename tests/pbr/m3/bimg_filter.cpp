// M3-T02. Stream only the defined GGX RGB channels, in mip/face/row order.
#include <bx/allocator.h>
#include <bx/error.h>
#include <bimg/encode.h>
#include <cstdio>
#include <cstring>
#include <memory>

namespace
{
    using Image = std::unique_ptr<bimg::ImageContainer, decltype(&bimg::imageFree)>;

    bool writeRgb(FILE* file, const bimg::ImageContainer& image, int size, int levels)
    {
        if (!image.m_cubeMap || image.m_format != bimg::TextureFormat::RGBA32F
            || image.m_numMips != levels)
            return false;
        for (int level = 0; level < levels; ++level, size /= 2)
        {
            for (int face = 0; face < 6; ++face)
            {
                bimg::ImageMip mip;
                if (!bimg::imageGetRawData(image, face, level, image.m_data, image.m_size, mip)
                    || mip.m_width != unsigned(size) || mip.m_height != unsigned(size)
                    || mip.m_size != unsigned(size*size*16))
                    return false;
                for (int i = 0; i < size*size; ++i)
                    if (std::fwrite(mip.m_data + 16*i, 12, 1, file) != 1)
                        return false;
            }
        }
        return true;
    }
}

int main(int argc, char** argv)
{
    if (argc != 3)
        return 1;
    const bool filter = std::strcmp(argv[1], "ggx") == 0;
    const int size = filter ? 64 : 65;
    bx::DefaultAllocator allocator;
    bx::Error error;
    Image pano(bimg::imageAlloc(&allocator, bimg::TextureFormat::RGBA32F, 4*size, 2*size,
                                0, 1, false, false), bimg::imageFree);
    if (!pano || std::fread(pano->m_data, pano->m_size, 1, stdin) != 1 || std::getc(stdin) != EOF)
        return 2;
    Image cube(bimg::imageCubemapFromLatLongRgba32F(&allocator, *pano, true, &error), bimg::imageFree);
    if (!error.isOk() || !cube)
        return 3;
    FILE* output = std::fopen(argv[2], "wbx");
    if (!output || !writeRgb(output, *cube, size, 1))
        return 4;
    if (filter)
    {
        Image chain(bimg::imageCubemapRadianceFilter(&allocator, *cube,
                    bimg::LightingModel::Ggx, &error), bimg::imageFree);
        if (!error.isOk() || !chain || !writeRgb(output, *chain, size, 7))
            return 5;
    }
    return std::fclose(output) == 0 ? 0 : 6;
}
