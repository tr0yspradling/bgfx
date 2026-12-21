// Deterministic directional refinement of the environment integrals.
// All directions below are local to the sky. Keep the sampling frame
// attached to the viewer so that rotating the sky does not rotate a seam.
#define PBR_VISIBLE 256
#define PBR_EMITTER 64

vec3 pbrAcross(vec3 axis)
{
    vec3 up = abs(axis.y) < 0.95 ? vec3(0.0, 1.0, 0.0) : vec3(1.0, 0.0, 0.0);
    return normalize(cross(up, axis));
}

vec2 pbrSpiral(vec2 d)
{
    // Advance by pi*(3-sqrt(5)). Each polar stratum has one sample.
    return vec2(-0.7373688781 * d.x - 0.6754902943 * d.y,
                 0.6754902943 * d.x - 0.7373688781 * d.y);
}

vec3 pbrResidual(vec3 ray, float area)
{
    // A central source texel subtends 4/512^2. Across a cube face the
    // solid angle shrinks with the cube of the dominant component.
    vec3 mag = abs(ray);
    float major = max(max(mag.x, mag.y), mag.z);
    // Half the footprint area balances blur against unresolved detail.
    float level = 0.5 * log2(max(1.0, area * 32768.0 / (major * major * major)));
    return textureCubeLod(s_pbrSource, ray, level).rgb;
}

vec3 pbrEmitterRay(vec3 x, vec3 y, vec2 phase, float u)
{
    // Invert the exponential in 1-S.L. At schema 1 sharpness the far
    // hemisphere carries less than a single float32 subnormal.
    float offset = -log(u) / u_pbrSun.w;
    return u_pbrSun.xyz * (1.0 - offset) + (x * phase.x + y * phase.y) * sqrt(offset * (2.0 - offset));
}

vec3 pbrEscape(vec3 f0, float vh, float nv, float nl, float a2, float qv)
{
    float d = 1.0 - clamp(vh, 0.0, 1.0);
    float sq = d * d;
    vec3 fresnel = f0 + (1.0 - f0) * (sq * sq * d);
    float escape = nl * (nv + qv) / (nl * qv + nv * pbrSmithRoot(nl, a2));
    return fresnel * escape;
}

float pbrInverseDensity(vec3 n, vec3 h, float a2, float qv, float nv)
{
    // The visible GGX distribution in light space is D(H)/(2*(nv+qv)).
    vec3 tangent = cross(n, h);
    float width = a2 + (1.0 - a2) * dot(tangent, tangent);
    return 6.28318530718 * (nv + qv) * width * width / a2;
}

vec3 pbrIndirectSingle(vec3 n, vec3 v, vec3 x, float nv, float alpha, vec3 f0,
                       vec3 response, vec3 prior)
{
    vec3 y = cross(n, x);
    float a2 = alpha * alpha;
    float qv = pbrSmithRoot(nv, a2);
    vec3 stretched = (v * alpha + n * (nv * (1.0 - alpha))) / qv;
    float height = 1.0 + nv / qv;
    vec2 phase = vec2(1.0, 0.0);
    vec3 flux = vec3_splat(0.0);
    vec3 mass = vec3_splat(0.0);
    vec3 compact = vec3_splat(0.0);
    float fraction = u_pbrSun.w * float(PBR_EMITTER) / (6.28318530718 * float(PBR_VISIBLE));
    for (int i = 0; i < PBR_VISIBLE; ++i)
    {
        // A uniform cap in stretched space supplies a visible halfway
        // normal. Unstretch before reflecting the original view.
        float z = 1.0 - height * ((float(i) + 0.5) / float(PBR_VISIBLE));
        vec3 sum = stretched + n * z + (x * phase.x + y * phase.y) * sqrt(max(0.0, 1.0 - z * z));
        vec3 h = normalize(alpha * sum + n * ((1.0 - alpha) * dot(n, sum)));
        float vh = dot(v, h);
        vec3 l = 2.0 * vh * h - v;
        float nl = dot(n, l);
        if (nl > 0.0)
        {
            vec3 w = pbrEscape(f0, vh, nv, nl, a2, qv);
            float invP = pbrInverseDensity(n, h, a2, qv, nv);
            flux += w * pbrResidual(l, invP / float(PBR_VISIBLE));
            mass += w;
            if (u_pbrSun.w > 0.0)
            {
                vec3 dist = l - u_pbrSun.xyz;
                float profile = exp(-0.5 * u_pbrSun.w * dot(dist, dist));
                compact += w * (profile / (1.0 + invP * fraction * profile));
            }
        }
        phase = pbrSpiral(phase);
    }
    if (u_pbrSun.w > 0.0)
    {
        // Balance the two actual sampling densities at each ray. The
        // compact emitter and the visible lobe can each be narrower.
        vec3 sx = pbrAcross(u_pbrSun.xyz);
        vec3 sy = cross(u_pbrSun.xyz, sx);
        phase = vec2(1.0, 0.0);
        for (int j = 0; j < PBR_EMITTER; ++j)
        {
            float u = (float(j) + 0.5) / float(PBR_EMITTER);
            vec3 l = pbrEmitterRay(sx, sy, phase, u);
            vec3 sum = v + l;
            float nl = dot(n, l);
            if (nl > 0.0 && dot(sum, sum) >= 1.0e-12)
            {
                vec3 h = normalize(sum);
                vec3 w = pbrEscape(f0, dot(h, v), nv, nl, a2, qv);
                float invP = pbrInverseDensity(n, h, a2, qv, nv);
                compact += w * (u / (1.0 + invP * fraction * u));
            }
            phase = pbrSpiral(phase);
        }
    }
    // Use the matched reflectance as the integral of the kernel. Give
    // any unresolved mass the normalized prefilter. Renormalize excess
    // quadrature weight so a constant sky preserves the furnace result.
    float invCount = 1.0 / float(PBR_VISIBLE);
    vec3 integrated = (flux + compact * u_pbrPeak.rgb) * (u_pbrPeak.w * invCount);
    vec3 estimate = mass * invCount;
    vec3 scale = min(vec3_splat(1.0), response / max(estimate, vec3_splat(1.0e-24)));
    return integrated * scale + prior * max(vec3_splat(0.0), response - estimate);
}

#define PBR_RINGS 16
#define PBR_RING_SAMPLES 24
#define PBR_BROAD_SOURCE 32

// Correct the baked cosine integral by estimating ratios under the same
// incident field. A constant field has ratio one in both channels.
void pbrBroad(vec3 n, vec3 x, float roughness, float kd, vec3 irradiance,
              out vec3 ambient, out vec3 bounce)
{
    vec3 y = cross(n, x);
    vec3 cosine = vec3_splat(0.0);
    vec3 diffuse = vec3_splat(0.0);
    vec3 trapped = vec3_splat(0.0);
    vec3 mass = vec3_splat(0.0);
    vec2 start = vec2(1.0, 0.0);
    for (int j = 0; j < PBR_RINGS; ++j)
    {
        // mu=u^2 resolves the sharp variation of 1-E near the horizon.
        float u = (float(j) + 0.5) / float(PBR_RINGS);
        float mu = u * u;
        float radius = sqrt(1.0 - mu * mu);
        vec2 ab = pbrLookup(mu, roughness).xy;
        vec3 w = vec3(1.0, pbrAvailable(ab, kd), pbrLoss(ab)) * (4.0 * mu * u / float(PBR_RINGS));
        vec3 ring = vec3_splat(0.0);
        vec2 phase = start;
        float area = 12.56637061436 * u / float(PBR_RING_SAMPLES * PBR_RINGS);
        for (int i = 0; i < PBR_RING_SAMPLES; ++i)
        {
            vec3 l = n * mu + (x * phase.x + y * phase.y) * radius;
            ring += pbrResidual(l, area);
            // Rotate around the ring by 2 pi / 24.
            phase = vec2(0.9659258263 * phase.x - 0.2588190451 * phase.y,
                         0.2588190451 * phase.x + 0.9659258263 * phase.y);
        }
        ring *= 1.0 / float(PBR_RING_SAMPLES);
        cosine += w.x * ring;
        diffuse += w.y * ring;
        trapped += w.z * ring;
        mass += w;
        start = pbrSpiral(start);
    }
    vec3 normalizer = 1.0 / max(mass, vec3_splat(1.0e-24));
    cosine *= normalizer.x;
    diffuse *= normalizer.y;
    trapped *= normalizer.z;
    if (u_pbrSun.w > 0.0)
    {
        vec3 sx = pbrAcross(u_pbrSun.xyz);
        vec3 sy = cross(u_pbrSun.xyz, sx);
        vec2 phase = vec2(1.0, 0.0);
        vec3 peak = u_pbrPeak.rgb * (2.0 / (u_pbrSun.w * float(PBR_BROAD_SOURCE)));
        for (int j = 0; j < PBR_BROAD_SOURCE; ++j)
        {
            float u = (float(j) + 0.5) / float(PBR_BROAD_SOURCE);
            float mu = clamp(dot(n, pbrEmitterRay(sx, sy, phase, u)), 0.0, 1.0);
            vec2 ab = pbrLookup(mu, roughness).xy;
            cosine += mu * peak;
            diffuse += (mu * pbrAvailable(ab, kd) * normalizer.y) * peak;
            trapped += (mu * pbrLoss(ab) * normalizer.z) * peak;
            phase = pbrSpiral(phase);
        }
    }
    // Select unit gain for a channel with no sampled incident energy.
    vec3 floorRGB = vec3_splat(1.0e-24);
    vec3 denominator = max(cosine, floorRGB);
    ambient = irradiance * ((diffuse + (denominator - cosine)) / denominator);
    bounce = irradiance * ((trapped + (denominator - cosine)) / denominator);
}
