#ifndef BGFX_PBR_H_HEADER_GUARD
#define BGFX_PBR_H_HEADER_GUARD

#include "bgfx.h"

namespace bgfx::pbr
{
    /// Compare against BuildInfo::packageCompatibility before using
    /// any descriptor. Revision 8 adds prepared punctual lights.
    inline constexpr uint32_t kInterfaceRevision = 8;

    /// Static library identity. This layout is frozen for getBuildInfo().
    /// An incompatible layout requires a new query symbol. Check the two
    /// prefix fields before reading any other field, including pointers.
    struct BuildInfo
    {
        uint32_t queryVersion;  //!< Must be 1.
        uint32_t structSize;    //!< Must equal sizeof(BuildInfo).
        const char* buildId;    //!< SHA-256 of package inputs, empty for unpackaged builds.
        const char* forkCommit; //!< Full Git HEAD before local changes, empty if unpackaged.
        uint32_t packageCompatibility; //!< PBR interface revision.
        uint32_t bgfxApi;
        uint32_t shaderBinary;
        uint32_t environmentSchema; //!< Zero means unsupported.
        uint32_t assetSchema;       //!< Zero means unsupported.
    };

    /// The enabled library owns the result and strings for its lifetime.
    /// Safe before initialization. Reject missing or mismatched package IDs.
    [[nodiscard]] const BuildInfo& getBuildInfo() noexcept;

    enum class ValidationStatus
    {
        Ok,
        Disabled,
        DeviceNotInitialized,
        DuplicateContext,
        UnsupportedRenderer,
        InvalidViewCount,
        ViewOutOfRange,
        ViewCollision,
        Suspended,
        IncompatibleTarget,
        UnsupportedColor,
        UnsupportedDepth,
        InvalidState,
        StaleHandle,
        InvalidResource,
        MissingVariant,
        AllocationFailed,
        DeviceLost,
        LightLimit,
    };

    struct Extent
    {
        uint32_t width;
        uint32_t height;
    };

    /// Borrow the host's view IDs in execution order for the duration of
    /// the call. Both target extents are in drawable pixels.
    struct FramePlan
    {
        const ViewId* views;
        uint16_t count;
        Extent color;
        Extent depth;
        uint16_t sceneIndex = 0; //!< Index of the PBR scene in the ordered view list.
    };

    /// Check a single-sample RGBA16F + D24S8 plan without touching the device
    /// or validating live attachments. Pass a snapshot from an initialized
    /// device, or nullptr before initialization and after shutdown.
    /// Requires the static bgfx library built with PBR enabled.
    [[nodiscard]] ValidationStatus validateFrame(const Caps* _caps, const FramePlan& _plan);

    struct Context;

    struct FrameTargets
    {
        TextureHandle color = BGFX_INVALID_HANDLE;
        TextureHandle depth = BGFX_INVALID_HANDLE;
        FrameBufferHandle framebuffer = BGFX_INVALID_HANDLE;
        Extent size{};
        uint64_t epoch = 0;
        uint64_t generation = 0;
    };

    /// The host guarantees the supplied metadata and keeps both render
    /// textures alive through replacement or context destruction.
    struct BorrowedTargets
    {
        TextureHandle color;
        TextureHandle depth;
        Extent size;
        TextureFormat::Enum colorFormat;
        TextureFormat::Enum depthFormat;
        uint8_t samples;
    };

    struct TextureRef
    {
        uint64_t epoch = 0;
        uint32_t generation = 0;
        uint16_t slot = UINT16_MAX;
    };

    /// Borrow a live transient position (float3) and UV (float2) stream
    /// and a compatible program and sampler from the host.
    struct TexturedDraw
    {
        const TransientVertexBuffer* vertices;
        uint32_t first;
        uint32_t count;
        ProgramHandle program;
        UniformHandle sampler;
        TextureRef texture;
        uint64_t state;
    };

    /// Context calls run on the API thread. Supply a null owning pointer
    /// and the live device capabilities, or nullptr before initialization.
    /// DeviceLost invalidates the context permanently. End any encoder
    /// and destroy before shutdown. Never copy the owning pointer.
    [[nodiscard]] ValidationStatus create(Context*& _out, const Caps* _caps);
    [[nodiscard]] ValidationStatus destroy(Context*& _context);

    /// A successful prepare opens a frame and publishes borrowed handles.
    /// The host binds views and advances bgfx after finishFrame. Rebind
    /// after reset. Suspension and failure leave prior outputs untouched
    /// and do not open a frame. Replacement budget counts nominal bytes
    /// (8 color + 4 depth per pixel), excluding existing resources.
    [[nodiscard]] ValidationStatus prepareFrame(Context&, const FramePlan&, FrameTargets& _out,
                                                uint64_t _maxReplacementBytes = UINT64_MAX);
    /// Same lifecycle as prepareFrame, with single-sample RGBA32F and
    /// D24S8 (16 + 4 nominal bytes per pixel). Changing precision requires
    /// replacement even at the same size. Never falls back to RGBA16F.
    [[nodiscard]] ValidationStatus prepareFloatFrame(Context&, const FramePlan&, FrameTargets& _out,
                                                     uint64_t _maxReplacementBytes = UINT64_MAX);
    [[nodiscard]] ValidationStatus prepareBorrowedFrame(Context&, const FramePlan&,
                                                        const BorrowedTargets&, FrameTargets& _out);
    /// Validate a saved target set before binding. Rejected replacements
    /// preserve the previous set. A successful replacement invalidates it,
    /// even if bgfx later reuses the same handle indices.
    [[nodiscard]] ValidationStatus validateTargets(Context&, const FrameTargets&);
    /// Pass a clean encoder. Submit to the selected scene view and discard all state.
    [[nodiscard]] ValidationStatus submitTextured(Context&, Encoder&, const TexturedDraw&);
    [[nodiscard]] ValidationStatus finishFrame(Context&);

    /// Between frames only. Up to 64 slots per context. Keep imported
    /// textures live until release. Reserve before dispatching CPU work,
    /// then complete on the API thread with tightly packed RGBA8 bytes.
    /// Release also cancels a reservation. Late completions are rejected.
    [[nodiscard]] ValidationStatus registerTexture(Context&, TextureHandle, TextureRef& _out);
    [[nodiscard]] ValidationStatus reserveTexture(Context&, TextureRef& _out);
    [[nodiscard]] ValidationStatus completeTexture(Context&, TextureRef, uint16_t _width, uint16_t _height,
                                                   const void* _rgba8, uint32_t _bytes);
    [[nodiscard]] ValidationStatus release(Context&, TextureRef);

    enum class MaterialMap { BaseColor, MetallicRoughness };

    /// Linear, unassociated factors in [0,1]. Coverage is always opaque.
    /// The default-constructed reference supplies a white texel. The
    /// authored roughness is independent of the minimum evaluation width.
    struct Material
    {
        float baseColor[4] = {1,1,1,1};
        float metallic = 1;
        float roughness = 1;
        TextureRef baseColorMap{};
        TextureRef metallicRoughnessMap{};
    };

    struct MaterialRef
    {
        uint64_t epoch = 0;
        uint32_t generation = 0;
        uint16_t slot = UINT16_MAX;
    };

    /// Register a borrowed, sampleable, single-sample RGBA8 2D map. As for
    /// borrowed targets the caller guarantees the description and lifetime.
    /// Use BGFX_TEXTURE_SRGB for base color and linear storage for data.
    [[nodiscard]] ValidationStatus registerMaterialTexture(Context&, TextureHandle, Extent,
                                                          MaterialMap, TextureRef& _out);
    /// Finish an existing reservation with owned, tightly packed RGBA8 data.
    [[nodiscard]] ValidationStatus completeMaterialTexture(Context&, TextureRef, MaterialMap,
                                                          uint16_t _width, uint16_t _height,
                                                          const void* _rgba8, uint32_t _bytes);

    /// Up to 256 instances. Create, edit and destroy only between frames.
    /// A successful edit replaces the entire description atomically on the
    /// API thread. Referenced maps cannot be released until unbound.
    [[nodiscard]] ValidationStatus createMaterial(Context&, const Material&, MaterialRef& _out);
    [[nodiscard]] ValidationStatus updateMaterial(Context&, MaterialRef, const Material&);
    [[nodiscard]] ValidationStatus inspectMaterial(Context&, MaterialRef, Material& _out);
    [[nodiscard]] ValidationStatus destroyMaterial(Context&, MaterialRef);

    /// CPU evaluation of a single unfiltered pair of normalized texels and
    /// a world-space shading normal. Supply white for absent textures. This
    /// helper uses the factors only and does not dereference GPU resources.
    struct MaterialTexels
    {
        float baseColorSrgb[4] = {1,1,1,1};
        float metallicRoughness[4] = {1,1,1,1};
        float normal[3] = {0,0,1};
    };

    struct MaterialInputs
    {
        float baseColor[4];  //!< Linear RGB and unassociated alpha.
        float metallic;
        float roughness;
        float effectiveRoughness;
        float ggxAlpha;
        float normal[3];
    };

    /// Invalid factors or samples leave the output untouched.
    [[nodiscard]] ValidationStatus evaluateMaterial(const Material&, const MaterialTexels&,
                                                    MaterialInputs& _out);

    /// Position in meters, unit shading normal and one UV pair. Supply
    /// counterclockwise triangles viewed from the front. Orient normals
    /// consistently with the surface. The host supplies view/projection.
    struct SurfaceVertex
    {
        float position[3];
        float normal[3];
        float uv[2];
    };

    struct SurfaceRef
    {
        uint64_t epoch = 0;
        uint32_t generation = 0;
        uint16_t slot = UINT16_MAX;
    };

    /// Copy validated triangle data between frames. Up to 64 surfaces.
    [[nodiscard]] ValidationStatus createSurface(Context&, const SurfaceVertex*, uint32_t _count, SurfaceRef& _out);
    [[nodiscard]] ValidationStatus destroySurface(Context&, SurfaceRef);

    /// Immutable bytes borrowed only for the duration of the call.
    struct PackageBytes
    {
        const uint8_t* data = nullptr;
        uint32_t size = 0;
    };

    struct AssetRef
    {
        uint64_t epoch = 0;
        uint32_t generation = 0;
        uint16_t slot = UINT16_MAX;
    };

    struct AssetBounds
    {
        float minimum[3], maximum[3];
    };

    struct AssetPrimitive
    {
        enum Flags : uint32_t
        {
            Tangent = 1, UV0 = 2, UV1 = 4, Color = 8, DoubleSided = 16,
            GeneratedNormal = 32, GeneratedTangent = 64
        };
        uint32_t mesh, primitive, material, flags;
        uint32_t firstVertex, vertexCount, firstIndex, indexCount;
        AssetBounds bounds;
    };

    struct AssetInstance
    {
        uint32_t node, mesh, firstPrimitive, primitiveCount;
        float world[16]; //!< Column-major, in meters.
        int32_t parity; //!< Sign of the world transform determinant.
        AssetBounds bounds;
    };

    struct AssetBinding
    {
        uint32_t texture; //!< Index into AssetInfo::textures, UINT32_MAX for a missing map.
        uint32_t uv, wrapS, wrapT, magFilter, minFilter; //!< glTF sampler values.
    };

    struct AssetMaterial
    {
        enum Map { BaseColor, MetallicRoughness, Occlusion, Normal, Emission, Count };
        float baseColor[4], metallic, roughness, occlusionStrength, normalScale, emissive[3], alphaCutoff;
        bool masked;
        AssetBinding maps[Count];
    };

    struct AssetTexture
    {
        enum class Role { Color, Data, Normal };
        TextureHandle handle = BGFX_INVALID_HANDLE;
        uint32_t image;
        Role role; //!< Linear RGBA32F. Normal RGB is already signed.
        uint32_t width, height, levels;
    };

    inline constexpr uint32_t kMaxLocalLights = 8;

    /// One world-space instance. Direction points FROM the source.
    struct PunctualLight
    {
        enum class Type : uint32_t { Directional, Point, Spot };
        Type type = Type::Point;
        float position[3] = {0,0,0}; //!< Meters.
        float direction[3] = {0,0,-1}; //!< Nonzero for directional and spot.
        float color[3] = {1,1,1}; //!< Linear RGB multiplier in [0,1].
        float intensity = 1; //!< Candela for a local source, lux for a directional source.
        float range = 0; //!< Zero for unbounded. Positive meters for a local cutoff.
        float innerConeAngle = 0; //!< Spot half angles in radians.
        float outerConeAngle = 0.7853981634f;
    };

    /// Immutable views borrowed until asset or context destruction or device loss.
    /// Do not modify, destroy or register the underlying bgfx handles.
    /// One packed float stream contains position3, normal3, tangent4, UV0/1
    /// (two components each) and color4. Indices are uint32 local to each
    /// primitive. Bind the corresponding vertex and index ranges together.
    struct AssetInfo
    {
        VertexBufferHandle vertices = BGFX_INVALID_HANDLE;
        IndexBufferHandle indices = BGFX_INVALID_HANDLE;
        uint32_t scene = 0, vertexCount = 0, indexCount = 0;
        uint32_t primitiveCount = 0, instanceCount = 0, materialCount = 0, textureCount = 0;
        const AssetPrimitive* primitives = nullptr;
        const AssetInstance* instances = nullptr;
        const AssetMaterial* materials = nullptr;
        const AssetTexture* textures = nullptr;
        AssetBounds bounds{};
        const PunctualLight* lights = nullptr; //!< Selected scene traversal order.
        uint32_t lightCount = 0;
    };

    /// Between frames, load a schema 1 or 2 scene.bin from the matching offline
    /// tool. Pass an empty reference. The context owns up to eight scenes.
    /// The caller may release the package bytes as soon as this returns.
    [[nodiscard]] ValidationStatus loadAsset(Context&, PackageBytes, AssetRef& _out);
    [[nodiscard]] ValidationStatus inspectAsset(Context&, AssetRef, AssetInfo& _out);
    /// After the last use, between frames. Clears the reference on success.
    [[nodiscard]] ValidationStatus destroyAsset(Context&, AssetRef& _ref);

    enum EnvironmentTexture : uint8_t
    {
        SourceCube, DiffuseCube, SpecularCube, BasisTable, CompactTable, EnvironmentTextureCount
    };

    /// Environment schema 1. Supply a bounded SHA-256 implementation
    /// that writes 32 bytes and makes no bgfx calls.
    struct EnvironmentPackage
    {
        PackageBytes index{}; //!< environment.bin, little endian
        PackageBytes textures[EnvironmentTextureCount]{}; //!< KTX1 in EnvironmentTexture order
        bool (*sha256)(const void* _bytes, uint32_t _size, uint8_t* _digest) = nullptr;
    };

    /// Pin both values outside the package. The key covers semantic bake
    /// inputs. The index digest binds the exact runtime parameters and bytes.
    struct EnvironmentIdentity
    {
        uint8_t key[32]{};
        uint8_t indexSha256[32]{};
    };

    struct EnvironmentRef
    {
        uint64_t epoch = 0;
        uint32_t generation = 0;
        uint16_t slot = UINT16_MAX;
    };

    struct EnvironmentInfo
    {
        TextureHandle textures[EnvironmentTextureCount] = {
            BGFX_INVALID_HANDLE, BGFX_INVALID_HANDLE, BGFX_INVALID_HANDLE, BGFX_INVALID_HANDLE, BGFX_INVALID_HANDLE
        };
        EnvironmentIdentity identity{};
        float axis[3]{}; //!< Unit compact emitter direction in local environment space.
        float sharpness = 0; //!< Zero when the entire sky resides in SourceCube.
        float peak[3]{}; //!< Scaled linear RGB radiance of the optional emitter.
    };

    /// CPU-only. Validate all descriptors, hashes, levels and values.
    [[nodiscard]] ValidationStatus validateEnvironment(const EnvironmentPackage&, const EnvironmentIdentity&);

    /// Between frames. A default reference requests a new slot (up to eight).
    /// A live reference replaces that slot and changes generation. Failure
    /// preserves all existing references and objects. Identical tables share
    /// a texture within the context. The context owns all uploaded textures.
    [[nodiscard]] ValidationStatus replaceEnvironment(Context&, const EnvironmentPackage&,
                                                     const EnvironmentIdentity&, EnvironmentRef& _inOut);
    /// Borrow until replacement, release or context destruction. Never
    /// destroy, update or re-register any of the returned texture handles.
    [[nodiscard]] ValidationStatus inspectEnvironment(Context&, EnvironmentRef, EnvironmentInfo& _out);
    [[nodiscard]] ValidationStatus destroyEnvironment(Context&, EnvironmentRef);

    /// Tightly packed native floats, 256 x 256, A, B, mean A, mean B.
    /// Revision 2 uses x = sqrt(N.V) and y = (effective roughness - .06)/.94.
    /// The caller verifies the source manifest before handing over the bytes.
    struct ReflectanceBasis
    {
        const float* rgba = nullptr;
        uint32_t bytes = 0;
        uint32_t revision = 2;
    };

    /// Punctual requires PBR_GEOMETRY=1 and PBR_PUNCTUAL=1 in both paths.
    /// Use the same variant for preflight and configuration.
    enum class LightVariant : uint8_t { Directional, Punctual };

    /// Call before creating the verified surface shaders. Checks the shared
    /// uniform namespace without creating or resizing any uniforms. Reserve
    /// s_pbr* and u_pbr* names and serialize shader setup on the API thread.
    [[nodiscard]] ValidationStatus preflightLighting(Context&);
    [[nodiscard]] ValidationStatus preflightLighting(Context&, LightVariant);

    /// Borrow a matching live surface program until replacement or destruction.
    /// Copies the table. On failure the previous configuration remains usable.
    [[nodiscard]] ValidationStatus configureLighting(Context&, ProgramHandle, const ReflectanceBasis&);
    [[nodiscard]] ValidationStatus configureLighting(Context&, ProgramHandle, const ReflectanceBasis&, LightVariant);

    /// An environment pipeline requires the seven-sampler environment
    /// variant. The selected environment supplies its own reflectance
    /// table. As with configureLighting, preflight before shader creation.
    /// Successful configuration replaces the prior lighting pipeline.
    [[nodiscard]] ValidationStatus preflightEnvironmentLighting(Context&);
    [[nodiscard]] ValidationStatus preflightEnvironmentLighting(Context&, LightVariant);
    [[nodiscard]] ValidationStatus configureEnvironmentLighting(Context&, ProgramHandle);
    [[nodiscard]] ValidationStatus configureEnvironmentLighting(Context&, ProgramHandle, LightVariant);

    /// Diffuse and Specular isolate the direct terms. DiffuseTotal
    /// and SpecularTotal include the environment. SourceRadiance and
    /// Irradiance use the normal as the lookup direction. Prefiltered
    /// shows incident radiance about the view reflection before Fresnel.
    enum class LightingMode : uint8_t
    {
        Combined, Direct, Diffuse, Specular, Normal, BaseColor, Inputs, Basis, Diagnostics,
        DirectSingle, DirectMultiple, Environment, EnvironmentDiffuse,
        EnvironmentSingle, EnvironmentMultiple, EnvironmentSpecular,
        SourceRadiance, Irradiance, Prefiltered, DiffuseTotal, SpecularTotal,
        Illuminance, //!< Punctual variant. Unscaled direct RGB lux including incidence.
        LightDiagnostics //!< RGB counts of skipped centers, guarded distances and local lights.
    };

    /// The same energy convention applies to the directional light,
    /// environment and dielectric diffuse budget for the whole frame.
    enum class Scattering : uint8_t { Single, Compensated };

    struct EnvironmentLight
    {
        EnvironmentRef handle{};
        /// Local-to-world quaternion XYZW. The snapshot normalizes it.
        /// A positive quarter turn about Y moves the +Z marker to +X.
        float rotation[4] = {0,0,0,1};
        float intensity = 1; //!< Finite, nonnegative multiplier before exposure.
    };

    struct Lighting
    {
        float eye[3] = {0,0,1}; //!< World position or direction TO viewer for orthographic.
        bool orthographic = false;
        float toLight[3] = {0,0,1}; //!< World direction TO the source.
        float illuminance[3] = {1,1,1}; //!< Normal-incidence RGB lux.
        float storageScale = 1; //!< Apply to all radiance. Undo before display and measurement.
        LightingMode mode = LightingMode::Combined;
        Scattering scattering = Scattering::Single;
        float uniformSky[3] = {0,0,0}; //!< Constant incident RGB for configureLighting.
        EnvironmentLight environment{}; //!< Use with configureEnvironmentLighting and zero uniformSky.
    };

    /// One immutable snapshot per prepared frame. Provide the same camera
    /// as the view transform. All ordinary draws must share the storage scale.
    [[nodiscard]] ValidationStatus setLighting(Context&, const Lighting&);

    /// Replace toLight and illuminance with the complete direct list for this
    /// frame. Requires the punctual variant. An empty list leaves only sky.
    /// Up to one directional source plus kMaxLocalLights points and spots.
    /// Copies values during the call. An error leaves the frame unset.
    [[nodiscard]] ValidationStatus setLighting(Context&, const Lighting&, const PunctualLight*, uint32_t _count);

    struct LitDraw
    {
        SurfaceRef surface{};
        MaterialRef material{};
        uint32_t first = 0;
        uint32_t count = 0;
        /// Column-major affine rotation, positive uniform scale and translation.
        float model[16] = {1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1};
    };

    /// Record opaque, depth-tested triangles and discard all draw state.
    [[nodiscard]] ValidationStatus submitLit(Context&, Encoder&, const LitDraw&);
}

#endif // BGFX_PBR_H_HEADER_GUARD
