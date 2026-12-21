$input a_position, a_texcoord0
$output v_sampleUV

#include <bgfx_shader.sh>

void main()
{
    gl_Position = vec4(a_position, 1.0);
    v_sampleUV = a_texcoord0;
}
