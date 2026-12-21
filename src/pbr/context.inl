#pragma once

#include "contract.inl"
#include "resources.inl"
#include <new>

namespace bgfx::pbr::detail
{
    inline void retire(const FrameTargets& _targets, bool _borrowed)
    {
        if (isValid(_targets.framebuffer))
            bgfx::destroy(_targets.framebuffer);
        if (!_borrowed)
        {
            if (isValid(_targets.depth))
                bgfx::destroy(_targets.depth);
            if (isValid(_targets.color))
                bgfx::destroy(_targets.color);
        }
    }

    inline ValidationStatus replaceTargets(Context& _ctx, Extent _size, const BorrowedTargets* _pair,
                                           uint64_t _budget, TextureFormat::Enum _format)
    {
        if (_size.width > UINT16_MAX || _size.height > UINT16_MAX)
            return ValidationStatus::IncompatibleTarget;
        const FrameTargets& current = _ctx.targets;
        const bool sameSize = current.size.width == _size.width && current.size.height == _size.height;
        FrameTargets next{};
        next.size = _size;
        if (_pair)
        {
            if (_pair->size.width != _size.width || _pair->size.height != _size.height
            ||  _pair->samples != 1 || _pair->colorFormat != _format
            ||  _pair->depthFormat != TextureFormat::D24S8)
                return ValidationStatus::IncompatibleTarget;
            const bool keepColor = _ctx.borrowed && current.color.idx == _pair->color.idx;
            const bool keepDepth = _ctx.borrowed && current.depth.idx == _pair->depth.idx;
            if ((keepColor || keepDepth) && !sameSize)
                return ValidationStatus::IncompatibleTarget;
            if (keepColor && keepDepth)
                return ValidationStatus::Ok;
            if (_pair->color.idx == _pair->depth.idx
            ||  (!keepColor && !canImport(_ctx, _pair->color))
            ||  (!keepDepth && !canImport(_ctx, _pair->depth)))
                return ValidationStatus::InvalidResource;
            next.color = _pair->color;
            next.depth = _pair->depth;
        }
        else if (sameSize && !_ctx.borrowed && _ctx.colorFormat == _format)
            return ValidationStatus::Ok;

        if (current.generation == UINT64_MAX)
            return ValidationStatus::AllocationFailed;
        next.epoch = _ctx.epoch;
        next.generation = current.generation + 1;
        if (!isTextureValid(0, false, 1, _format, BGFX_TEXTURE_NONE)
        ||  !isTextureValid(0, false, 1, _format, BGFX_TEXTURE_RT))
            return ValidationStatus::UnsupportedColor;
        if (!isTextureValid(0, false, 1, TextureFormat::D24S8, BGFX_TEXTURE_RT))
            return ValidationStatus::UnsupportedDepth;

        if (!_pair)
        {
            const uint16_t width = uint16_t(_size.width);
            const uint16_t height = uint16_t(_size.height);
            const uint64_t pixels = uint64_t(width) * height;
            const uint64_t colorBytes = pixels * (_format == TextureFormat::RGBA32F ? 16 : 8);
            if (_budget >= colorBytes)
                next.color = createTexture2D(width, height, false, 1, _format, BGFX_TEXTURE_RT);
            if (!isValid(next.color))
                return ValidationStatus::AllocationFailed;
            if (_budget >= colorBytes + pixels * 4)
                next.depth = createTexture2D(width, height, false, 1, TextureFormat::D24S8, BGFX_TEXTURE_RT);
            if (!isValid(next.depth))
            {
                retire(next, false);
                return ValidationStatus::AllocationFailed;
            }
        }

        Attachment attachments[2];
        attachments[0].init(next.color, Access::Write, 0, 1, 0, BGFX_ATTACHMENT_NONE);
        attachments[1].init(next.depth, Access::Write, 0, 1, 0, BGFX_ATTACHMENT_NONE);
        const bool compatible = isFrameBufferValid(2, attachments);
        if (compatible)
            next.framebuffer = createFrameBuffer(2, attachments, false);
        if (!isValid(next.framebuffer))
        {
            retire(next, _pair != nullptr);
            return compatible ? ValidationStatus::AllocationFailed : ValidationStatus::IncompatibleTarget;
        }

        retire(current, _ctx.borrowed);
        _ctx.targets = next;
        _ctx.colorFormat = _format;
        _ctx.borrowed = _pair != nullptr;
        return ValidationStatus::Ok;
    }

    inline ValidationStatus prepare(Context& _ctx, const FramePlan& _plan, FrameTargets& _out,
                                    const BorrowedTargets* _pair, uint64_t _budget, TextureFormat::Enum _format)
    {
        if (deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (_ctx.recording)
            return ValidationStatus::InvalidState;
        return prepareChecked(&_ctx.caps, _plan, [&] {
            const ValidationStatus status = replaceTargets(_ctx, _plan.color, _pair, _budget, _format);
            if (status == ValidationStatus::Ok)
            {
                _ctx.scene = _plan.views[_plan.sceneIndex];
                _ctx.recording = true;
                _ctx.lit = false;
                _out = _ctx.targets;
            }
            return status;
        }, _format);
    }
}

namespace bgfx::pbr
{
    ValidationStatus create(Context*& _out, const Caps* _caps)
    {
        return detail::createChecked(_caps, _out != nullptr, [&] {
            if (!detail::sameDevice(*_caps))
                return ValidationStatus::DeviceLost;
            // Serialized on the single device API thread, including reinitialization.
            static uint64_t epoch = 0;
            if (epoch == UINT64_MAX)
                return ValidationStatus::AllocationFailed;
            Context* ctx = new (std::nothrow) Context{*_caps, ++epoch};
            if (!ctx)
                return ValidationStatus::AllocationFailed;
            _out = ctx;
            return ValidationStatus::Ok;
        });
    }

    ValidationStatus destroy(Context*& _ctx)
    {
        if (!_ctx || _ctx->recording)
            return ValidationStatus::InvalidState;
        detail::retire(_ctx->targets, _ctx->borrowed);
        detail::retire(_ctx->pipeline);
        for (auto& slot : _ctx->environments)
            detail::retireEnvironment(*_ctx, slot);
        for (const auto& slot : _ctx->surfaces)
            if (isValid(slot.vertices))
                bgfx::destroy(slot.vertices);
        for (detail::TextureSlot& slot : _ctx->textures)
            detail::retire(slot);
        delete _ctx;
        _ctx = nullptr;
        return ValidationStatus::Ok;
    }

    ValidationStatus prepareFrame(Context& _ctx, const FramePlan& _plan, FrameTargets& _out, uint64_t _budget)
    {
        return detail::prepare(_ctx, _plan, _out, nullptr, _budget, TextureFormat::RGBA16F);
    }

    ValidationStatus prepareFloatFrame(Context& _ctx, const FramePlan& _plan, FrameTargets& _out, uint64_t _budget)
    {
        return detail::prepare(_ctx, _plan, _out, nullptr, _budget, TextureFormat::RGBA32F);
    }

    ValidationStatus prepareBorrowedFrame(Context& _ctx, const FramePlan& _plan,
                                          const BorrowedTargets& _pair, FrameTargets& _out)
    {
        return detail::prepare(_ctx, _plan, _out, &_pair, 0, TextureFormat::RGBA16F);
    }

    ValidationStatus validateTargets(Context& _ctx, const FrameTargets& _snapshot)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        const auto& active = _ctx.targets;
        if (!_snapshot.generation || _snapshot.epoch != _ctx.epoch || _snapshot.generation != active.generation
        ||  _snapshot.color.idx != active.color.idx || _snapshot.depth.idx != active.depth.idx
        ||  _snapshot.framebuffer.idx != active.framebuffer.idx || _snapshot.size.width != active.size.width
        ||  _snapshot.size.height != active.size.height)
            return ValidationStatus::StaleHandle;
        return ValidationStatus::Ok;
    }

    ValidationStatus submitTextured(Context& _ctx, Encoder& _encoder, const TexturedDraw& _draw)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (!_ctx.recording)
            return ValidationStatus::InvalidState;
        if (!isValid(_draw.program))
            return ValidationStatus::MissingVariant;
        TextureHandle texture;
        const ValidationStatus status = detail::resolveTexture(_ctx, _draw.texture, texture);
        if (status != ValidationStatus::Ok)
            return status;
        const TransientVertexBuffer* vertices = _draw.vertices;
        if (!isValid(_draw.sampler) || !vertices || !vertices->data || !isValid(vertices->handle)
        ||  vertices->stride != sizeof(float) * 5 || !_draw.count
        ||  uint64_t(_draw.first) + _draw.count > vertices->size / vertices->stride)
            return ValidationStatus::InvalidResource;

        _encoder.setVertexBuffer(0, vertices, _draw.first, _draw.count);
        _encoder.setTexture(0, _draw.sampler, texture, BGFX_SAMPLER_POINT | BGFX_SAMPLER_U_CLAMP | BGFX_SAMPLER_V_CLAMP);
        _encoder.setState(_draw.state);
        _encoder.submit(_ctx.scene, _draw.program, 0, BGFX_DISCARD_ALL);
        return ValidationStatus::Ok;
    }

    ValidationStatus finishFrame(Context& _ctx)
    {
        if (detail::deviceLost(_ctx))
            return ValidationStatus::DeviceLost;
        if (!_ctx.recording)
            return ValidationStatus::InvalidState;
        _ctx.recording = false;
        return ValidationStatus::Ok;
    }
}
