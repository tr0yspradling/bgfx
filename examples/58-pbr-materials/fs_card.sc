$input v_uv

#include <bgfx_shader.sh>

uniform vec4 u_cardLight;

// An ordinary Lambert draw, independent of the microfacet shader. The
// stream supplies the card's reflectance and the cosine of incidence.
void main()
{
    vec3 card = u_cardLight.rgb * (v_uv.x * max(0.0, v_uv.y) / 3.141592653589793);
    gl_FragColor = vec4(card, 1.0);
}
