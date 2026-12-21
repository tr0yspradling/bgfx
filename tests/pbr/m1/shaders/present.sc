$input v_sampleUV

#include <bgfx_shader.sh>

SAMPLER2D(s_linearHDR, 0);

// Unit exposure. The diagnostic ramp is neutral and needs no gamut compression.
float encodeChannel(float x)
{
    return x <= 0.0031308 ? 12.92 * x : 1.055 * pow(x, 1.0 / 2.4) - 0.055;
}

void main()
{
    vec3 scene = texture2D(s_linearHDR, v_sampleUV).rgb;
    float luminance = dot(scene, vec3(0.2126, 0.7152, 0.0722));
    vec3 display = scene / (1.0 + luminance);
    gl_FragColor = vec4(encodeChannel(display.r), encodeChannel(display.g),
                        encodeChannel(display.b), 1.0);
}
