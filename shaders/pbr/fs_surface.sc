$input v_world, v_normal, v_uv

#include <bgfx_shader.sh>
#include "reflectance.sh"

SAMPLER2D(s_pbrBase, 0);
SAMPLER2D(s_pbrData, 1);
uniform vec4 u_pbrPaint;
uniform vec4 u_pbrMaterial;
uniform vec4 u_pbrEye;
uniform vec4 u_pbrLight;
uniform vec4 u_pbrLux;
uniform vec4 u_pbrSky;
#if PBR_ENVIRONMENT
#   if PBR_ENVIRONMENT != 2
#       error Expected environment lighting revision 2
#   endif
#   include "environment.sh"
#   include "indirect.sh"
#endif

#if PBR_PUNCTUAL
#   if PBR_PUNCTUAL != 1 || !PBR_GEOMETRY
#       error Punctual lighting requires revision 1 and geometric normals
#   endif
// Each source stores position/range, candela/inner cosine and axis/outer cosine.
uniform vec4 u_pbrLocal[24];
#endif

#if PBR_GEOMETRY
vec3 pbrScaledEdge(vec3 edge)
{
    vec3 m = abs(edge);
    return edge / max(1.0e-30, max(m.x, max(m.y, m.z)));
}
#endif

void main()
{
    vec4 paint = u_pbrPaint * texture2D(s_pbrBase, v_uv);
    vec4 data = texture2D(s_pbrData, v_uv);
    vec2 authored = u_pbrMaterial.xy * data.bg;
    float roughness = max(0.06, authored.y);
    float alpha = roughness * roughness;
    int mode = int(u_pbrMaterial.z);

    vec3 eye = u_pbrEye.xyz - v_world * u_pbrEye.w;
    vec3 l = u_pbrLight.xyz;
    float n2 = dot(v_normal, v_normal);
    float v2 = dot(eye, eye);
    bool valid = n2 > 1.0e-16 && v2 > 1.0e-16;
    vec3 n = v_normal * inversesqrt(max(n2, 1.0e-16));
    vec3 v = eye * inversesqrt(max(v2, 1.0e-16));
#if PBR_GEOMETRY
    // An oblique facet may face the viewer even when its smooth normal
    // has rolled past the horizon. Compute the plane before divergence.
    // The submitted triangles are one sided, so orient toward the eye
    // independently of the backend's screen derivative convention.
    // Positive scaling preserves orientation and prevents loss of
    // the squared area when a scene is expressed in small units.
    vec3 geometric = cross(pbrScaledEdge(dFdx(v_world)), pbrScaledEdge(dFdy(v_world)));
    float size2 = dot(geometric, geometric);
    float side = dot(geometric, v);
    bool plane = size2 > 1.0e-30 && size2 < 1.0e30 && abs(side) > 0.0;
    geometric *= (side < 0.0 ? -1.0 : 1.0) * inversesqrt(max(size2, 1.0e-30));
    valid = valid && plane;
    bool fallback = valid && (dot(n, v) <= 0.0 || dot(n, geometric) <= 0.0);
    if (fallback)
        n = geometric;
#endif
    float nv = clamp(dot(n, v), 0.0, 1.0);
    float nl = clamp(dot(n, l), 0.0, 1.0);
    vec4 basis = pbrLookup(nv, roughness);
    vec3 sum = v + l;
    float length2 = dot(sum, sum);
    bool facing = nv > 0.0 && nl > 0.0;
#if PBR_GEOMETRY
    bool occluded = facing && plane && dot(geometric, l) <= 0.0;
    facing = facing && valid && !occluded;
#endif
    bool degenerate = length2 < 1.0e-12;
    float metal = authored.x;
    float meanEnergy = basis.z + basis.w;
    float kd = 0.0;
    vec3 k = vec3_splat(0.0);
    if (u_pbrSky.w > 0.5)
    {
        kd = pbrCompensation(vec3_splat(0.04), meanEnergy).x;
        k = mix(vec3_splat(kd), pbrCompensation(paint.rgb, meanEnergy), metal);
    }
    vec3 multiple = k * pbrLoss(basis.xy);
    vec3 diffuseBudget = (1.0 - metal) * paint.rgb * pbrAvailable(basis.xy, kd);
    vec3 diffuse = vec3_splat(0.0);
    vec3 directSingle = vec3_splat(0.0);
    vec3 directMultiple = vec3_splat(0.0);
#if PBR_PUNCTUAL
    vec3 illuminance = vec3_splat(0.0);
    int count = int(u_pbrLight.w);
    vec3 diagnostics = vec3(0.0, 0.0, float(count));
    // Evaluate the sun first. Keep its horizon flags for diagnostic mode 8.
    for (int index = 0; index <= count; ++index)
    {
        vec3 intensity = u_pbrLux.rgb;
        bool visible = facing;
        if (index > 0)
        {
            int base = (index - 1) * 3;
            vec4 source = u_pbrLocal[base];
            vec4 power = u_pbrLocal[base + 1];
            vec4 axis = u_pbrLocal[base + 2];
            vec3 delta = source.xyz - v_world;
            float d2 = dot(delta, delta);
            if (d2 == 0.0)
            {
                diagnostics.r += 1.0;
                continue;
            }
            // Guard only inverse square. Range and cone use actual distance.
            if (d2 < 0.0001)
                diagnostics.g += 1.0;
            l = delta * inversesqrt(d2);
            nl = clamp(dot(n, l), 0.0, 1.0);
            visible = nv > 0.0 && nl > 0.0 && dot(geometric, l) > 0.0;
            sum = v + l;
            length2 = dot(sum, sum);
            float weight = 1.0 / max(d2, 0.0001);
            if (source.w > 0.0)
            {
                float ratio = min(sqrt(d2) / source.w, 1.0);
                float square = ratio * ratio;
                float taper = 1.0 - square * square;
                weight *= taper * taper;
            }
            if (axis.w != -2.0)
                weight *= smoothstep(axis.w, power.w, -dot(axis.xyz, l));
            intensity = power.rgb * weight;
        }
#else
    {
        bool visible = facing;
        vec3 intensity = u_pbrLux.rgb;
#endif
        if (valid && visible && length2 >= 1.0e-12)
        {
            vec2 incident = pbrLookup(nl, roughness).xy;
            vec3 flux = intensity * nl;
#if PBR_PUNCTUAL
            illuminance += flux;
#endif
            directSingle += flux * pbrDirectSingle(n, v, sum * inversesqrt(length2), nv, nl,
                                                   alpha, paint.rgb, metal);
            // Table validation checks that the average deficit survives
            // packing. Its strictly positive value is shared across this row.
            directMultiple += flux * multiple * (pbrLoss(incident) / (3.141592653589793 * (1.0 - meanEnergy)));
            diffuse += flux * diffuseBudget * (pbrAvailable(incident, kd) /
                       (3.141592653589793 * pbrAvailable(basis.zw, kd)));
        }
    }
    vec3 skyDiffuse = vec3_splat(0.0);
    vec3 skySingle = vec3_splat(0.0);
    vec3 skyMultiple = vec3_splat(0.0);
#if PBR_ENVIRONMENT
    // Interpolating opposing, valid endpoint normals can yield zero.
    // A cube sample needs a direction even on predicated shader paths.
    bool hasNormal = n2 > 1.0e-16;
    vec3 localNormal = pbrLocal(hasNormal ? n : vec3(0.0, 0.0, 1.0));
    vec3 irradiance = hasNormal ? textureCubeLod(s_pbrIrradiance, localNormal, 0.0).rgb * u_pbrPeak.w
                                : vec3_splat(0.0);
    vec3 filtered = vec3_splat(0.0);
#else
    vec3 irradiance = u_pbrSky.rgb;
    vec3 filtered = u_pbrSky.rgb;
#endif
    if (valid && nv > 0.0)
    {
#if PBR_ENVIRONMENT
        vec3 localRay = pbrLocal(2.0 * nv * n - v);
        filtered = pbrPrefiltered(localRay, roughness);
#endif
        vec3 f0 = mix(vec3_splat(0.04), paint.rgb, metal);
#if PBR_ENVIRONMENT
        // Use camera up in world space. A valid camera never views
        // along its own up axis. Keep diagnostic views finite even if
        // their explicit direction disagrees with the view transform.
        vec3 up = mul(vec4(0.0, 1.0, 0.0, 0.0), u_view).xyz;
        vec3 right = cross(up, v);
        vec3 across = dot(right, right) > 1.0e-12 ? normalize(right) : pbrAcross(v);
        vec3 x = pbrLocal(across - (v + n) * (dot(n, across) / (1.0 + nv)));
        vec3 ambient;
        vec3 bounce;
        pbrBroad(localNormal, x, roughness, kd, irradiance, ambient, bounce);
        skyDiffuse = ambient * diffuseBudget;
        skyMultiple = bounce * multiple;
        skySingle = pbrIndirectSingle(localNormal, pbrLocal(v), x, nv, alpha, f0,
                                      f0 * basis.x + basis.y, filtered);
#else
        skyDiffuse = irradiance * diffuseBudget;
        skySingle = filtered * (f0 * basis.x + basis.y);
        skyMultiple = irradiance * multiple;
#endif
    }
    vec3 directSpecular = directSingle + directMultiple;
    vec3 direct = diffuse + directSpecular;
    vec3 skySpecular = skySingle + skyMultiple;
    vec3 sky = skyDiffuse + skySpecular;
    vec3 radiance = direct + sky;
    if (mode == 1) radiance = direct;
    if (mode == 2) radiance = diffuse;
    if (mode == 3) radiance = directSpecular;
    if (mode == 9) radiance = directSingle;
    if (mode == 10) radiance = directMultiple;
    if (mode == 11) radiance = sky;
    if (mode == 12) radiance = skyDiffuse;
    if (mode == 13) radiance = skySingle;
    if (mode == 14) radiance = skyMultiple;
    if (mode == 15) radiance = skySpecular;
#if PBR_ENVIRONMENT
    if (mode == 16) radiance = hasNormal ? pbrSource(localNormal) : vec3_splat(0.0);
    if (mode == 17) radiance = irradiance;
    if (mode == 18) radiance = filtered;
    if (mode == 19) radiance = diffuse + skyDiffuse;
    if (mode == 20) radiance = directSpecular + skySpecular;
#endif
    vec4 result = vec4(radiance * u_pbrMaterial.w, 1.0);
    if (mode == 4) result = vec4(n * 0.5 + 0.5, 1.0);
    if (mode == 5) result = paint;
    if (mode == 6) result = vec4(authored, alpha, 1.0);
    if (mode == 7) result = basis;
    if (mode == 8) result = vec4(valid ? 0.0 : 1.0, facing ? 0.0 : 1.0,
                                  facing && degenerate ? 1.0 : 0.0, 1.0);
#if PBR_GEOMETRY
    // The blue channel distinguishes a geometric fallback (0.5) from
    // a degenerate half vector (1). Cancellation remains invalid (red).
    if (mode == 8)
    {
        if (nv <= 0.0) result.r = 1.0;
        if (occluded) result.g = 0.5;
        if (fallback && !(facing && degenerate)) result.b = 0.5;
    }
#endif
#if PBR_PUNCTUAL
    if (mode == 21) result = vec4(illuminance, 1.0);
    if (mode == 22) result = vec4(diagnostics, 1.0);
#endif
    gl_FragColor = result;
}
