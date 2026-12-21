// Linear-light microfacet response. Coefficients are direction A and B
// followed by their cosine-weighted averages at the same roughness.
SAMPLER2D(s_pbrBasis, 2);

vec4 pbrLookup(float mu, float roughness)
{
    vec2 cell = vec2(sqrt(mu), (roughness - 0.06) / 0.94) * 255.0;
    vec2 xy = (floor(cell) + 0.5) / 256.0;
    vec2 blend = fract(cell);
    // In the first eight intervals the small energy deficit is closer
    // to linear in the view cosine. Interpolate between the same knots
    // using (x²-i²)/((i+1)²-i²), with x=i+t, avoiding cancellation.
    if (cell.x < 8.0)
    {
        float twice = 2.0 * floor(cell.x);
        blend.x *= (twice + blend.x) / (twice + 1.0);
    }
    // Four exact centers allow float32 lookup even without linear filtering
    // for that format. The sampler clamps the extra tap at the far edge.
    vec2 stepUV = vec2(1.0 / 256.0, 0.0);
    vec4 a = texture2DLod(s_pbrBasis, xy, 0.0);
    vec4 b = texture2DLod(s_pbrBasis, xy + stepUV.xy, 0.0);
    vec4 c = texture2DLod(s_pbrBasis, xy + stepUV.yx, 0.0);
    vec4 d = texture2DLod(s_pbrBasis, xy + stepUV.xx, 0.0);
    return mix(mix(a, b, blend.x), mix(c, d, blend.x), blend.y);
}

float pbrSmithRoot(float x, float a2)
{
    return sqrt(a2 + (1.0 - a2) * x * x);
}

// Inputs are unit vectors. Reject either back face and a degenerate half
// vector in the caller. Return the BRDF, before projected illuminance.
vec3 pbrDirectSingle(vec3 n, vec3 v, vec3 h, float nv, float nl, float alpha, vec3 paint, float metal)
{
    float a2 = alpha * alpha;
    float nh = clamp(dot(n, h), 0.0, 1.0);
    vec3 perp = cross(n, h);
    float width = dot(perp, perp) + a2 * nh * nh;
    float distribution = a2 / (3.141592653589793 * width * width);
    float visibility = 0.5 / (nl * pbrSmithRoot(nv, a2) + nv * pbrSmithRoot(nl, a2));
    float edge = 1.0 - clamp(dot(v, h), 0.0, 1.0);
    float square = edge * edge;
    float fifth = square * square * edge;
    vec3 dielectric = vec3_splat(0.04);
    vec3 conductorF = paint * (1.0 - fifth) + fifth;
    vec3 insulatorF = dielectric * (1.0 - fifth) + fifth;
    return mix(insulatorF, conductorF, metal) * (distribution * visibility);
}

// A validated directional row has A+B <= 1. Roundoff in the four
// interpolated taps can move the unit grazing limit a few ulps above 1.
float pbrLoss(vec2 ab)
{
    return max(0.0, 1.0 - (ab.x + ab.y));
}

vec3 pbrCompensation(vec3 f0, float meanEnergy)
{
    vec3 f = f0 + (1.0 - f0) / 21.0;
    return (f * f * meanEnergy) / ((1.0 - f) + f * meanEnergy);
}

// Dielectric 1-R rewritten as an absorption budget plus the unused
// trapped energy. Avoid subtracting two almost-white grazing responses.
float pbrAvailable(vec2 ab, float kd)
{
    return 0.96 * ab.x + pbrLoss(ab) * (1.0 - kd);
}
