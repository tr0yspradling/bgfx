// Optional host-side diagnostics. The host owns views, frame boundaries
// and the lifetime of the source. Only single-sample RGBA float targets.
#pragma once
#include <bgfx/bgfx.h>
#include <cstdlib>
#include <cstring>

namespace capture
{
class Readback
{
public:
    Readback() = default;
    Readback(const Readback&) = delete;
    Readback& operator=(const Readback&) = delete;

    ~Readback()
    {
        // Never allow an outstanding GPU write to target freed storage.
        if (pending)
            std::abort();
        if (bgfx::isValid(region.handle))
            bgfx::destroy(region.handle);
        std::free(buffer);
    }

    bool allocate(uint16_t width, uint16_t height, bgfx::TextureFormat::Enum format)
    {
        constexpr uint64_t flags = BGFX_TEXTURE_BLIT_DST | BGFX_TEXTURE_READ_BACK;
        if (buffer || !width || !height || width > bgfx::getCaps()->limits.maxTextureSize
            || height > bgfx::getCaps()->limits.maxTextureSize
            || (format != bgfx::TextureFormat::RGBA16F && format != bgfx::TextureFormat::RGBA32F)
            || !bgfx::isTextureValid(0, false, 1, format, flags))
            return false;
        const uint64_t bytes = uint64_t(width)*height*(format == bgfx::TextureFormat::RGBA16F ? 8 : 16);
        if (bytes > UINT32_MAX)
            return false;
        length = uint32_t(bytes);
        buffer = std::malloc(length);
        if (!buffer)
            return false;
        region.init(bgfx::createTexture2D(width, height, false, 1, format, flags), 0, 0, width, height);
        return bgfx::isValid(region.handle);
    }

    // Source must have the same format and extent. Reserve a view that runs
    // AFTER the last writer. At this pin blits precede draws within a view.
    bool queue(bgfx::ViewId view, bgfx::TextureHandle source)
    {
        if (pending || !bgfx::isValid(region.handle) || !bgfx::isValid(source)
            || source.idx == region.handle.idx || view >= bgfx::getCaps()->limits.maxViews)
            return false;
        bgfx::TextureRegion src;
        src.init(source, 0, 0, region.width, region.height);
        std::memset(buffer, 0xff, length); // NaN in either format if the read never writes.
        bgfx::blit(view, region, src);
        ready = bgfx::read(region, buffer);
        pending = true;
        return true;
    }

    // Compare modulo 2^32, allowing at most half a counter period in flight.
    bool waiting(uint32_t frame) const { return pending && frame-ready >= 0x80000000u; }
    const void* take(uint32_t frame)
    {
        if (!pending || waiting(frame))
            return nullptr;
        pending = false;
        return buffer;
    }
    uint32_t completion() const { return ready; }
    uint32_t size() const { return length; }
    const bgfx::TextureRegion& destination() const { return region; }

private:
    bgfx::TextureRegion region;
    void* buffer = nullptr;
    uint32_t ready = 0, length = 0;
    bool pending = false;
};
} // namespace capture
