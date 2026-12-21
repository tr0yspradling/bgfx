// M3-T02 host audit. Input is a fixed, trusted marker fixture from bimg_ktx.py.
#include <bx/bx.h>
#include <bx/error.h>
#include <bx/readerwriter.h>
#include <bimg/bimg.h>
#include <cstdio>
#include <cstring>
#include <vector>

int main(int argc, char** argv)
{
    if (argc != 3)
        return 1;
    const bool lut = !std::strcmp(argv[1], "lut");
    const unsigned edge = !std::strcmp(argv[1], "diffuse") ? 32 : 256;
    const unsigned levels = !std::strcmp(argv[1], "specular") ? 7 : 1;
    const unsigned faces = lut ? 1 : 6;
    const unsigned stride = lut ? 16 : 8;
    const auto format = lut ? bimg::TextureFormat::RGBA32F : bimg::TextureFormat::RGBA16F;

    unsigned size = 64;
    for (unsigned l = 0; l < levels; ++l)
        size += 4 + (edge >> l) * (edge >> l) * stride * faces;
    std::vector<unsigned char> typed(size), written(size), raw;
    if (std::fread(typed.data(), 1, size, stdin) != size || std::getc(stdin) != EOF)
        return 2;
    unsigned offset = 64;
    for (unsigned l = 0; l < levels; ++l)
    {
        offset += 4;
        const unsigned count = (edge >> l) * (edge >> l) * stride * faces;
        raw.insert(raw.end(), typed.data() + offset, typed.data() + offset + count);
        offset += count;
    }

    bx::Error error;
    bx::StaticMemoryBlockWriter writer(written.data(), size);
    const int bytes = bimg::imageWriteKtx(&writer, format, faces == 6, edge, edge,
                                          0, levels, 1, false, raw.data(), &error);
    if (!error.isOk() || bytes != int(size))
        return 3;
    auto* file = std::fopen(argv[2], "wbx");
    if (!file || std::fwrite(written.data(), 1, size, file) != size || std::fclose(file))
        return 4;

    for (const auto* blob : {typed.data(), written.data()})
    {
        bimg::ImageContainer image{};
        if (!bimg::imageParse(image, blob, size, &error) || !error.isOk()
            || !image.m_ktx || image.m_srgb || image.m_width != edge || image.m_height != edge
            || image.m_depth != 0 || image.m_format != format || image.m_cubeMap != (faces == 6)
            || image.m_numMips != levels || image.m_numLayers != 1 || image.m_offset != 64)
            return 5;
        std::printf("%s hasAlpha=%d\n", blob == typed.data() ? "typed" : "bimg", image.m_hasAlpha);
        offset = 0;
        for (unsigned l = 0; l < levels; ++l)
        {
            const unsigned width = edge >> l;
            for (unsigned face = 0; face < faces; ++face)
            {
                bimg::ImageMip mip{};
                if (!bimg::imageGetRawData(image, face, l, blob, size, mip)
                    || mip.m_width != width || mip.m_height != width || mip.m_depth != 1
                    || mip.m_format != format || mip.m_bpp != stride * 8 || mip.m_blockSize != stride
                    || mip.m_size != width * width * stride
                    || std::memcmp(mip.m_data, raw.data() + offset, mip.m_size))
                    return 6;
                std::printf("level=%u face=%u edge=%u bytes=%u exact\n", l, face, width, mip.m_size);
                offset += mip.m_size;
            }
        }
    }
}
