// Sample-only label texture. The display pass decodes straight sRGB and
// premultiplies again in linear light before compositing over the scene.
#pragma once

#import <AppKit/AppKit.h>
#import <CoreText/CoreText.h>
#include <algorithm>
#include <cstdint>
#include <cstdlib>

class TypeLayer final
{
    CGContextRef context = nullptr;
    uint8_t* data = nullptr;

    void fill(uint32_t rgb, float opacity)
    {
        CGContextSetRGBFillColor(context, ((rgb>>16)&255)/255.0,
                                 ((rgb>>8)&255)/255.0, (rgb&255)/255.0, opacity);
    }

public:
    TypeLayer(unsigned width, unsigned height)
    {
        if (!width || !height) return;
        const size_t stride = size_t(width)*4;
        data = static_cast<uint8_t*>(std::calloc(height, stride));
        if (!data) return;
        CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
        if (!space) return;
        context = CGBitmapContextCreate(data, width, height, 8, stride, space,
            uint32_t(kCGBitmapByteOrder32Big) | uint32_t(kCGImageAlphaPremultipliedLast));
        CGColorSpaceRelease(space);
        if (!context) return;

        // Invert Quartz's upward Y axis while keeping the first row at the top.
        const double scale = std::min(width/1920.0, height/1280.0);
        CGContextTranslateCTM(context, (width-1920*scale)/2, (height+1280*scale)/2);
        CGContextScaleCTM(context, scale, -scale);
        CGContextClipToRect(context, CGRectMake(0, 0, 1920, 1280));
        CGContextSetShouldAntialias(context, true);
        CGContextSetShouldSmoothFonts(context, false); // Grayscale coverage on transparency.
    }

    TypeLayer(const TypeLayer&) = delete;
    TypeLayer& operator=(const TypeLayer&) = delete;
    ~TypeLayer()
    {
        if (context) CGContextRelease(context);
        std::free(data);
    }

    bool valid() const { return context != nullptr; }
    const uint8_t* pixels() const { return valid() ? data : nullptr; }

    // One line. Anchor the typographic advance left (0), center (1) or right (2).
    void text(NSString* label, float x, float y, float size, uint32_t rgb,
              float weight = 0, int align = 0, bool mono = false)
    {
        if (!valid() || !label.length || size <= 0) return;
        NSFont* font = mono ? [NSFont monospacedDigitSystemFontOfSize:size weight:weight]
                            : [NSFont systemFontOfSize:size weight:weight];
        NSAttributedString* string = [[NSAttributedString alloc] initWithString:label
            attributes:@{ NSFontAttributeName:font,
                          (__bridge NSString*)kCTForegroundColorFromContextAttributeName:@YES }];
        CTLineRef run = CTLineCreateWithAttributedString((__bridge CFAttributedStringRef)string);
        if (!run) return;
        CGFloat ascent;
        const double advance = CTLineGetTypographicBounds(run, &ascent, nullptr, nullptr);
        const double offset = align == 2 ? advance : align == 1 ? advance/2 : 0;
        fill(rgb, 1);
        CGContextSetTextMatrix(context, CGAffineTransformMakeScale(1, -1));
        CGContextSetTextPosition(context, x-offset, y+ascent);
        CTLineDraw(run, context);
        CFRelease(run);
    }

    void box(float x, float y, float width, float height, uint32_t rgb, float opacity = 1)
    {
        if (!valid() || width <= 0 || height <= 0) return;
        fill(rgb, opacity);
        CGContextFillRect(context, CGRectMake(x, y, width, height));
    }

    void line(float x0, float y0, float x1, float y1, float thickness,
              uint32_t rgb, float opacity = 1)
    {
        if (!valid() || thickness <= 0) return;
        CGContextSetRGBStrokeColor(context, ((rgb>>16)&255)/255.0,
                                   ((rgb>>8)&255)/255.0, (rgb&255)/255.0, opacity);
        CGContextSetLineWidth(context, thickness);
        const CGPoint segment[] = {{x0, y0}, {x1, y1}};
        CGContextStrokeLineSegments(context, segment, 2);
    }

    void disk(float cx, float cy, float radius, uint32_t rgb, float opacity = 1)
    {
        if (!valid() || radius <= 0) return;
        fill(rgb, opacity);
        CGContextFillEllipseInRect(context, CGRectMake(cx-radius, cy-radius, 2*radius, 2*radius));
    }
};
