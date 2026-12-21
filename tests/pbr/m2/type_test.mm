// Offline pixel checks for the host's transparent label texture.
#include "../../../examples/58-pbr-materials/type_macos.h"
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <cassert>

int main()
{
    @autoreleasepool
    {
        TypeLayer empty(0, 1280);
        assert(!empty.valid() && !empty.pixels());

        // Wide drawable, half scale, 32 px of padding on both sides.
        TypeLayer wide(1024, 640);
        assert(wide.valid());
        const auto pixel = [&](int x, int y) { return wide.pixels() + 4*(1024*y+x); };
        assert(!pixel(32, 0)[3]);
        wide.box(-100, 0, 300, 80, 0xf06020, 0.5f);
        const auto p = pixel(32, 0);
        assert(!pixel(31, 0)[3] && !pixel(132, 0)[3] && !pixel(32, 40)[3]);
        assert(std::abs(p[0]-120)<=1 && std::abs(p[1]-48)<=1
            && std::abs(p[2]-16)<=1 && std::abs(p[3]-128)<=1);
        wide.line(0, 100, 60, 100, 4, 0x123456);
        assert(!std::memcmp(pixel(40, 49), "\x12\x34\x56\xff", 4));
        assert(!pixel(40, 48)[3] && !pixel(40, 51)[3]);
        wide.disk(1900, 1260, 12, 0xff0000);
        assert(pixel(982, 630)[0]==255 && !pixel(987, 635)[3]);

        // Check anchors, partial coverage, and upright F strokes at 1x and 2x.
        for (int scale : {1, 2})
        {
            const int width = scale*1920;
            TypeLayer layer(width, scale*1344);
            assert(layer.valid());
            const auto sample = [&](int x, int y) { return layer.pixels() + 4*(width*y+x); };
            layer.box(0, -64, 16, 128, 0xffffff);
            assert(!sample(0, 32*scale-1)[3] && sample(0, 32*scale)[3]==255);
            NSGraphicsContext* before = NSGraphicsContext.currentContext;
            for (int align = 0; align < 3; ++align)
            {
                layer.text(@"0000", 500, 100+200*align, 64, 0x00ffff,
                           NSFontWeightSemibold, align, true);
                int left = width, right = 0, partial = 0;
                for (int y = scale*(132+200*align); y < scale*(212+200*align); ++y)
                for (int x = 250*scale; x < 750*scale; ++x)
                {
                    const auto rgba = sample(x, y);
                    if (!rgba[3]) continue;
                    assert(!rgba[0] && rgba[1]==rgba[3] && rgba[2]==rgba[3]);
                    if (rgba[3] < 255) ++partial;
                    if (x < left) left = x;
                    if (x > right) right = x;
                }
                assert(partial > 20 && right-left > 120*scale);
                int anchor = align==0 ? left : align==1 ? (left+right)/2 : right;
                assert(std::abs(anchor-500*scale) < 9*scale);
            }
            layer.text(@"F", 100, 0, 100, 0xffffff);
            // The F's upper bar spans significantly more columns than its foot.
            int first = 140*scale, last = 0, bar = 0, foot = 0;
            for (int y = 0; y < 140*scale; ++y)
            {
                int ink = 0;
                for (int x = 100*scale; x < 180*scale; ++x)
                    if (sample(x,y)[3]) ++ink;
                if (!ink) continue;
                first = std::min(first, y);
                last = y;
                if (y < 80*scale) bar = std::max(bar, ink);
                if (y > 110*scale) foot = std::max(foot, ink);
            }
            assert(first >= 32*scale && last < 140*scale && last-first > 60*scale);
            assert(foot > 4*scale && bar > 2*foot);
            assert(NSGraphicsContext.currentContext == before);
        }
        std::puts("PASS TypeLayer pixels, clipping, anchors, upright text, 1x/2x");
    }
}
