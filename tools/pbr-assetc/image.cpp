#include "image.h"

// Pinned bimg dependencies. Restrict both implementations to memory input.
// Disabling optional codecs leaves some internal helpers unused.
#if defined(__clang__)
#   pragma clang diagnostic push
#   pragma clang diagnostic ignored "-Wunused-function"
#   pragma clang diagnostic ignored "-Wunused-parameter"
#endif
#define LODEPNG_NO_COMPILE_CPP
#define LODEPNG_NO_COMPILE_ENCODER
#define LODEPNG_NO_COMPILE_DISK
#define LODEPNG_NO_COMPILE_ANCILLARY_CHUNKS
#include <lodepng/lodepng.cpp>

#define STB_IMAGE_IMPLEMENTATION
#define STB_IMAGE_STATIC
#define STBI_ONLY_JPEG
#define STBI_NO_STDIO
#define STBI_NO_LINEAR
#define STBI_NO_SIMD
#define STBI_MAX_DIMENSIONS 8192
#include <stb/stb_image.h>
#if defined(__clang__)
#   pragma clang diagnostic pop
#endif

namespace pbr_assetc
{
    namespace
    {
        bool fits(unsigned w, unsigned h, size_t remaining)
        {
            return w && h && w <= STBI_MAX_DIMENSIONS && h <= STBI_MAX_DIMENSIONS && w <= remaining / h;
        }

        // The JPEG decoder can return pixels for a frame with no scans.
        // Walk marker boundaries, skipping metadata by length, and require
        // a nonempty initial DC scan for every frame component before EOI.
        bool hasScans(const unsigned char* data, size_t size)
        {
            if (data[0] != 0xff || data[1] != 0xd8)
                return false;
            bool missing[256]{};
            unsigned remaining = 0;
            bool frame = false;
            size_t pos = 2;
            while (pos < size && data[pos] == 0xff)
            {
                while (pos < size && data[pos] == 0xff)
                    ++pos;
                if (pos == size)
                    return false;
                const unsigned marker = data[pos++];
                if (marker == 0xd9)
                    return frame && !remaining && pos == size;
                if (size-pos < 2)
                    return false;
                const size_t bytes = data[pos]*256 + data[pos+1];
                if (bytes < 2 || bytes > size-pos)
                    return false;
                if (marker >= 0xc0 && marker <= 0xc2)
                {
                    if (frame || bytes < 8 || !data[pos+7] || bytes != 8u + 3u*data[pos+7])
                        return false;
                    frame = true;
                    remaining = data[pos+7];
                    for (unsigned i = 0; i < remaining; ++i)
                        missing[data[pos+8+3*i]] = true;
                }
                if (marker != 0xda)
                {
                    pos += bytes;
                    continue;
                }
                if (!frame || bytes < 6 || !data[pos+2] || bytes != 6u + 2u*data[pos+2])
                    return false;
                if (data[pos+bytes-3] == 0 && (data[pos+bytes-1] >> 4) == 0)
                    for (unsigned i = 0; i < data[pos+2]; ++i)
                    {
                        bool& pending = missing[data[pos+3+2*i]];
                        if (pending)
                            --remaining;
                        pending = false;
                    }
                pos += bytes;
                bool content = false;
                while (pos < size)
                {
                    if (data[pos] != 0xff)
                        ++pos;
                    else if (pos+1 < size && data[pos+1] == 0) // Stuffed byte.
                        pos += 2;
                    else if (pos+1 < size && data[pos+1] >= 0xd0 && data[pos+1] <= 0xd7)
                    {
                        pos += 2;
                        continue;
                    }
                    else
                        break;
                    content = true;
                }
                if (!content)
                    return false;
            }
            return false;
        }

        void unpack(EncodedImage& out, unsigned w, unsigned h, const unsigned char* bytes, bool wide)
        {
            out.width = w;
            out.height = h;
            out.pixels.resize(size_t(w) * h);
            for (auto& pixel : out.pixels)
            {
                for (auto& channel : pixel)
                {
                    // LodePNG returns sixteen-bit samples in network byte order.
                    // Replicating an eight-bit byte gives the same fraction over 65535.
                    channel = wide ? bytes[0] * 256 + bytes[1] : bytes[0] * 257;
                    bytes += wide ? 2 : 1;
                }
            }
        }
    }

    bool decodeImage(const cgltf_data& source, size_t index, size_t& remainingPixels, EncodedImage& out, Diagnostic& error)
    {
        const auto path = "/images/" + std::to_string(index);
        auto invalid = [&] { return error.fail("image-decode", path, "Expected a complete PNG or JPEG image"); };
        auto limit = [&] { return error.fail("limit", path, "Image dimensions or pixel budget exceeded"); };

        if (index >= source.images_count || !source.bin || source.buffers_count != 1)
            return invalid();
        const auto& image = source.images[index];
        const auto* view = image.buffer_view;
        const size_t size = source.buffers[0].size;
        if (!view || !image.mime_type || view->buffer != source.buffers || view->stride ||
            size > source.bin_size || size > maxBufferBytes || view->offset > size ||
            view->size > size - view->offset || view->size < 4)
            return invalid();

        const auto* data = static_cast<const unsigned char*>(source.bin) + view->offset;
        const std::string_view mime(image.mime_type);
        if (mime == "image/png")
        {
            const auto* end = data + view->size;
            const auto* trailer = lodepng_chunk_find_const(data, end, "IEND");
            if (!trailer || trailer + 12 != end || lodepng_chunk_length(trailer))
                return invalid();
            LodePNGState state;
            lodepng_state_init(&state);
            unsigned w = 0, h = 0;
            const unsigned status = lodepng_inspect(&w, &h, &state, data, view->size);
            if (status || !fits(w, h, remainingPixels))
            {
                lodepng_state_cleanup(&state);
                return status ? invalid() : limit();
            }

            // Even Adam7 passes have at least one pixel per nonempty scanline.
            // Allow eight sample bytes and at most one filter byte per pixel.
            state.decoder.zlibsettings.max_output_size = size_t(w) * h * 9;
            const bool wide = state.info_png.color.bitdepth == 16;
            state.info_raw.colortype = LCT_RGBA;
            state.info_raw.bitdepth = wide ? 16 : 8;
            unsigned char* bytes = nullptr;
            const unsigned result = lodepng_decode(&bytes, &w, &h, &state, data, view->size);
            lodepng_state_cleanup(&state);
            if (!result)
                unpack(out, w, h, bytes, wide);
            lodepng_free(bytes);
            if (result)
                return invalid();
        }
        else if (mime == "image/jpeg")
        {
            const int n = int(view->size);
            int w, h, channels;
            if (!hasScans(data, view->size) || !stbi_info_from_memory(data, n, &w, &h, &channels))
                return invalid();
            if (!fits(w, h, remainingPixels))
                return limit();
            auto* bytes = stbi_load_from_memory(data, n, &w, &h, &channels, STBI_rgb_alpha);
            if (!bytes)
                return invalid();
            unpack(out, w, h, bytes, false);
            stbi_image_free(bytes);
        }
        else
            return invalid();

        remainingPixels -= out.pixels.size();
        return true;
    }
}
