// Environment schema 1. The instance carries the inverse unit quaternion,
// the local emitter axis and sharpness, and linear peak RGB plus intensity.
SAMPLERCUBE(s_pbrSource, 3);
SAMPLERCUBE(s_pbrIrradiance, 4);
SAMPLERCUBE(s_pbrSpecular, 5);
SAMPLER2D(s_pbrCompact, 6);
uniform vec4 u_pbrRotation;
uniform vec4 u_pbrSun;
uniform vec4 u_pbrPeak;

vec3 pbrLocal(vec3 d)
{
    vec3 q = u_pbrRotation.xyz;
    return normalize(d + 2.0 * cross(q, cross(q, d) + u_pbrRotation.w * d));
}

vec3 pbrSource(vec3 localRay)
{
    vec3 delta = localRay - u_pbrSun.xyz;
    float profile = exp(-0.5 * u_pbrSun.w * dot(delta, delta));
    return (textureCubeLod(s_pbrSource, localRay, 0.0).rgb + u_pbrPeak.rgb * profile) * u_pbrPeak.w;
}

float pbrCompact(vec3 localRay, float roughness)
{
    float angle = sqrt(min(1.0, 0.5 * length(localRay - u_pbrSun.xyz)));
    float row = log(roughness / 0.06) / log(1.0 / 0.06);
    vec2 cell = vec2(angle * 511.0, row * 127.0);
    vec2 stepUV = vec2(1.0 / 512.0, 1.0 / 128.0);
    vec2 xy = (floor(cell) + 0.5) * stepUV;
    vec2 blend = fract(cell);
    float a = texture2DLod(s_pbrCompact, xy, 0.0).x;
    float b = texture2DLod(s_pbrCompact, xy + vec2(stepUV.x, 0.0), 0.0).x;
    float c = texture2DLod(s_pbrCompact, xy + vec2(0.0, stepUV.y), 0.0).x;
    float d = texture2DLod(s_pbrCompact, xy + stepUV, 0.0).x;
    return mix(mix(a, b, blend.x), mix(c, d, blend.x), blend.y);
}

vec3 pbrPrefiltered(vec3 localRay, float roughness)
{
    float level = clamp(6.0 * (roughness - 0.06) / 0.94, 0.0, 6.0);
    vec3 filtered = textureCubeLod(s_pbrSpecular, localRay, level).rgb;
    if (u_pbrSun.w > 0.0)
        filtered += u_pbrPeak.rgb * pbrCompact(localRay, roughness);
    return filtered * u_pbrPeak.w;
}
