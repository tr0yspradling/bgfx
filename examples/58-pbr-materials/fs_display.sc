$input v_uv

#include <bgfx_shader.sh>

SAMPLER2D(s_sampleScene, 0);
SAMPLER2D(s_sampleLabels, 1);
uniform vec4 u_sampleDisplay;

float fromSRGB(float x)
{
    return x <= 0.04045 ? x / 12.92 : pow((x + 0.055) / 1.055, 2.4);
}

float toSRGB(float x)
{
    return x <= 0.0031308 ? 12.92 * x : 1.055 * pow(x, 1.0 / 2.4) - 0.055;
}

vec3 backdrop(vec2 uv, vec2 size)
{
    float scale = min(size.x / 1920.0, size.y / 1280.0);
    vec2 p = (uv - vec2_splat(0.5)) * size / scale + vec2(960.0, 640.0);
    vec2 wide = (p - vec2(915.0, 300.0)) / vec2(850.0, 770.0);
    vec2 key = (p - vec2(1570.0, 435.0)) / 325.0;
    return vec3(0.00518, 0.00750, 0.01096)
         + vec3(0.00284, 0.00479, 0.00668) * exp(-dot(wide, wide))
         + vec3(0.00230, 0.00310, 0.00400) * exp(-dot(key, key));
}

vec3 tone(vec3 scene)
{
    float y = dot(scene, vec3(0.2126, 0.7152, 0.0722));
    vec3 mapped = scene / (1.0 + y);
    float peak = max(mapped.r, max(mapped.g, mapped.b));
    if (peak > 1.0)
    {
        // Shorten the chroma vector at constant mapped luminance.
        float gray = y / (1.0 + y);
        mapped = gray + (mapped - gray) * ((1.0 - gray) / (peak - gray));
    }
    return mapped;
}

#if SAMPLE_ENVIRONMENT
#include "study_display.sh"
#endif

void main()
{
    vec4 hdr = texture2D(s_sampleScene, v_uv);
    vec3 scene = hdr.rgb / max(hdr.a, 0.000001);
    if (u_sampleDisplay.z < 0.5)
        scene = tone(scene);
#if SAMPLE_ENVIRONMENT
    vec3 color = mix(studyBackdrop(v_uv), scene, hdr.a);
#else
    vec3 color = mix(backdrop(v_uv, u_sampleDisplay.xy), scene, hdr.a);
#endif

    if (u_sampleDisplay.w > 0.5)
    {
        vec4 label = texture2D(s_sampleLabels, v_uv);
        vec3 rgb = clamp(label.rgb / max(label.a, 1.0 / 255.0), 0.0, 1.0);
        color = mix(color, vec3(fromSRGB(rgb.r), fromSRGB(rgb.g), fromSRGB(rgb.b)), label.a);
    }
    color = clamp(color, 0.0, 1.0);
    gl_FragColor = vec4(toSRGB(color.r), toSRGB(color.g), toSRGB(color.b), 1.0);
}
