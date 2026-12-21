$input a_position, a_normal, a_texcoord0
$output v_world, v_normal, v_uv

#include <bgfx_shader.sh>

void main()
{
    vec4 position = vec4(a_position, 1.0);
    gl_Position = mul(u_modelViewProj, position);
    v_world = mul(u_model[0], position).xyz;
    // submitLit accepts rotations with a positive uniform scale.
    v_normal = mul(u_model[0], vec4(a_normal, 0.0)).xyz;
    v_uv = a_texcoord0;
}
