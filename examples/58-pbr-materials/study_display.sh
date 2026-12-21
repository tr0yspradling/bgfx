// The narrow map covers one turn around world Y. Its middle faces +Z.
// Show the actual source with the same rotation and linear light scale.
SAMPLERCUBE(s_studySky, 2);
uniform vec4 u_studyYaw;
uniform vec4 u_studyAxis;
uniform vec4 u_studyPeak;

vec3 studyBackdrop(vec2 uv)
{
    vec2 size = u_sampleDisplay.xy;
    float scale = min(size.x / 1920.0, size.y / 1280.0);
    vec2 p = (uv - vec2_splat(0.5)) * size / scale + vec2(960.0, 640.0);
    vec2 offset = p - vec2(1005.0, 74.0);
    if (u_sampleDisplay.w > 0.5 && abs(offset.x) < 250.0 && abs(offset.y) < 40.0)
    {
        float phi = offset.x * (6.28318530718 / 500.0) - u_studyYaw.x;
        float theta = -offset.y * (1.6 / 80.0);
        vec3 ray = vec3(cos(theta) * sin(phi), sin(theta), cos(theta) * cos(phi));
        vec3 sky = textureCubeLod(s_studySky, ray, 2.0).rgb;
        sky += u_studyPeak.rgb * exp(u_studyAxis.w * min(0.0, dot(ray, u_studyAxis.xyz) - 1.0));
        return tone(sky * u_studyYaw.y);
    }

    // A neutral surround. No light from it enters the radiance target.
    vec2 d = (p - vec2(960.0, 405.0)) / vec2(1090.0, 490.0);
    return vec3(0.0051, 0.0063, 0.0088)
         + vec3(0.0090, 0.0110, 0.0130) * exp(-dot(d,d));
}
