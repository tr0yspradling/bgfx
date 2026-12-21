$input v_sampleUV
#include <bgfx_shader.sh>

#if CUBE
SAMPLERCUBE(s_cube, 0);
uniform vec4 u_grid; // width, face height, level, edge probes
#else
SAMPLER2D(s_plane, 0);
#endif

void main()
{
#if CUBE
    vec2 p = floor(v_sampleUV);
    float face = floor(p.y / u_grid.y);
    vec2 st = (p + 0.5) * 2.0 / u_grid.xy - vec2(1.0, 1.0 + 2.0*face);
    if (u_grid.w > 0.5)
    {
        st = vec2(0.0,0.0);
        if (p.x == 1.0) st.x = -1.0;
        if (p.x == 2.0) st.x = 1.0;
        if (p.x == 3.0) st.y = -1.0;
        if (p.x == 4.0) st.y = 1.0;
    }
    vec3 d = vec3(-st.x,-st.y,-1.0);
    if (face == 0.0) d = vec3(1.0,-st.y,-st.x);
    if (face == 1.0) d = vec3(-1.0,-st.y,st.x);
    if (face == 2.0) d = vec3(st.x,1.0,st.y);
    if (face == 3.0) d = vec3(st.x,-1.0,-st.y);
    if (face == 4.0) d = vec3(st.x,-st.y,1.0);
    gl_FragColor = textureCubeLod(s_cube,d,u_grid.z);
#else
    gl_FragColor = texture2DLod(s_plane,v_sampleUV,0.0);
#endif
}
