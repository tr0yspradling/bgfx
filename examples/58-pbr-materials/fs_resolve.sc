$input v_uv

#include <bgfx_shader.sh>

SAMPLER2D(s_sampleScene, 0);
uniform vec4 u_sampleSize;

void main()
{
    // The 2x source centers are a quarter of an output texel from v_uv.
    // Black clear samples contribute zero to both radiance and coverage.
    if (u_sampleSize.z > 1.0)
    {
        vec2 d = 0.25 / u_sampleSize.xy;
        vec4 top = texture2D(s_sampleScene, v_uv - d)
                 + texture2D(s_sampleScene, v_uv + vec2(d.x, -d.y));
        vec4 bottom = texture2D(s_sampleScene, v_uv + vec2(-d.x, d.y))
                    + texture2D(s_sampleScene, v_uv + d);
        gl_FragColor = (top + bottom) * 0.25;
    }
    else
    {
        gl_FragColor = texture2D(s_sampleScene, v_uv);
    }
}
