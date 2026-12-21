$input v_sampleUV

#include <bgfx_shader.sh>

SAMPLER2D(s_linearInput, 0);

void main()
{
    gl_FragColor = texture2D(s_linearInput, v_sampleUV);
}
