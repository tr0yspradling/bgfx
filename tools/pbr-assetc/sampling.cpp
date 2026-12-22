#include "textures.h"
#include <cmath>

namespace pbr_assetc
{
    namespace
    {
        using Color = std::array<double, 4>;

        float linear(double value)
        {
            return value <= 0.04045 ? float(value / 12.92) : float(std::pow((value + 0.055) / 1.055, 2.4));
        }

        // Coordinates in units of 1/dst texels make odd-sized footprints exact.
        struct Span
        {
            uint32_t start, end, dst;
            Span(uint32_t i, uint32_t src, uint32_t count) : start(i*src), end(start+src), dst(count) {}
            uint32_t weight(uint32_t j) const
            {
                return std::min(end, (j+1)*dst) - std::max(start, j*dst);
            }
        };

        Image reduce(const Image& src, Role role)
        {
            Image dst;
            dst.width = std::max(1u, src.width/2);
            dst.height = std::max(1u, src.height/2);
            dst.pixels.resize(size_t(dst.width)*dst.height);
            for (uint32_t y = 0; y < dst.height; ++y)
            {
                const Span v(y, src.height, dst.height);
                for (uint32_t x = 0; x < dst.width; ++x)
                {
                    const Span u(x, src.width, dst.width);
                    Color sum{};
                    for (uint32_t j = v.start/v.dst; j*v.dst < v.end; ++j)
                        for (uint32_t i = u.start/u.dst; i*u.dst < u.end; ++i)
                        {
                            const auto& p = src.pixels[j*src.width + i];
                            const double area = v.weight(j)*u.weight(i);
                            for (size_t k = 0; k < 4; ++k)
                                sum[k] += area * p[k];
                        }
                    const double area = src.width*src.height;
                    double divisor = area;
                    if (role == Role::Normal)
                    {
                        // Preserve cancellation as a zero vector for the per-sample diagnostic.
                        const double n = length({sum[0], sum[1], sum[2]});
                        if (n > area * std::numeric_limits<float>::epsilon())
                            divisor = n;
                        else
                            sum[0] = sum[1] = sum[2] = 0;
                    }
                    auto& p = dst.pixels[y*dst.width + x];
                    for (size_t k = 0; k < 3; ++k)
                        p[k] = float(sum[k] / divisor);
                    p[3] = float(sum[3] / area);
                }
            }
            return dst;
        }

        double coordinate(double uv, int size, cgltf_wrap_mode mode)
        {
            // Reduce before conversion to an integer, even for very large float UVs.
            if (mode == cgltf_wrap_mode_clamp_to_edge)
                return std::clamp(uv, 0.0, 1.0)*size;
            return std::fmod(uv, mode == cgltf_wrap_mode_repeat ? 1.0 : 2.0)*size;
        }

        int address(int i, int size, cgltf_wrap_mode mode)
        {
            if (mode == cgltf_wrap_mode_clamp_to_edge)
                return std::clamp(i, 0, size-1);
            const int period = mode == cgltf_wrap_mode_repeat ? size : 2*size;
            i %= period;
            if (i < 0)
                i += period;
            return i < size ? i : period-1-i;
        }

        Color blend(const Color& a, const Color& b, double t)
        {
            Color result;
            for (size_t k = 0; k < 4; ++k)
                result[k] = std::lerp(a[k], b[k], t);
            return result;
        }

        Color atLevel(const Image& image, const Binding& binding, const Element& uv, bool smooth)
        {
            const double u = coordinate(uv[0], image.width, binding.s) - (smooth ? 0.5 : 0);
            const double v = coordinate(uv[1], image.height, binding.t) - (smooth ? 0.5 : 0);
            const int x = int(std::floor(u)), y = int(std::floor(v));
            auto tap = [&](int i, int j) -> Color
            {
                const auto& p = image.pixels[address(j, image.height, binding.t)*image.width
                                           + address(i, image.width, binding.s)];
                return {p[0], p[1], p[2], p[3]};
            };
            if (!smooth)
                return tap(x, y);
            return blend(blend(tap(x, y), tap(x+1, y), u-x),
                         blend(tap(x, y+1), tap(x+1, y+1), u-x), v-y);
        }
    }

    void generateMips(Pyramid& view, const EncodedImage& src)
    {
        Image image{src.width, src.height, {}};
        image.pixels.resize(src.pixels.size());
        for (size_t i = 0; i < src.pixels.size(); ++i)
        {
            auto& p = image.pixels[i];
            const auto& rgba = src.pixels[i];
            for (size_t k = 0; k < 3; ++k)
            {
                // Subtract the midpoint before rounding to float. Near zero,
                // subtracting after conversion can visibly bias a normalized vector.
                if (view.role == Role::Normal)
                    p[k] = (2*rgba[k]-65535) / 65535.0f;
                else if (view.role == Role::Color)
                    p[k] = linear(rgba[k] / 65535.0);
                else
                    p[k] = rgba[k] / 65535.0f;
            }
            p[3] = rgba[3] / 65535.0f;
        }
        view.levels.push_back(std::move(image));
        while (view.levels.back().width > 1 || view.levels.back().height > 1)
            view.levels.push_back(reduce(view.levels.back(), view.role));
    }

    std::array<double, 4> sample(const Pyramid& view, const Binding& binding, const Element& uv, double lod)
    {
        const auto mode = lod <= 0 ? binding.mag : binding.min;
        const bool smooth = mode == cgltf_filter_type_linear
                         || mode == cgltf_filter_type_linear_mipmap_nearest
                         || mode == cgltf_filter_type_linear_mipmap_linear;
        const auto& levels = view.levels;
        if (mode == cgltf_filter_type_nearest || mode == cgltf_filter_type_linear)
            return atLevel(levels.front(), binding, uv, smooth);
        lod = std::clamp(lod, 0.0, double(levels.size()-1));
        if (mode == cgltf_filter_type_nearest_mipmap_nearest || mode == cgltf_filter_type_linear_mipmap_nearest)
            return atLevel(levels[size_t(std::round(lod))], binding, uv, smooth);
        const size_t lo = size_t(lod);
        const auto a = atLevel(levels[lo], binding, uv, smooth);
        if (lod == lo)
            return a;
        return blend(a, atLevel(levels[lo+1], binding, uv, smooth), lod-lo);
    }
}
