#version 330 core
// Everything behind the object (proto_v2.py frame(), in this order):
// spotlight backdrop (darken), rays, contact shadow (darken), base ring with
// halo / disc / light column / ripples, and the sparkles behind the object.
#include "fx_common.glsl"

uniform vec3  u_tint;       // black selects the original gem stand
uniform vec2  u_obj;        // stage object centre (where the object rests), px
uniform vec2  u_gem;        // current object centre (moves during pop / retract), px
uniform float u_ring_y;     // base ring centre y, px
uniform float u_k;          // timeline strength 0..1
uniform float u_tau;        // show time, s
uniform vec4  u_shadow;     // cx, cy, rx, ry (px)
uniform float u_shadow_k;
uniform vec2  u_ring_r;     // ring radii rx, ry (px)
uniform float u_backdrop;   // spotlight darkening, 1 on dark wallpapers, less on bright ones

out vec4 frag;

void main() {
    vec2 P = pix();
    float f = u_f;
    float fade = edge_fade(P);
    float k = u_k;

    // spotlight backdrop: darken around the stage (fx scales it)
    vec2 b = (P - (u_obj + vec2(0.0, 10.0 * f))) / (150.0 * f);
    float m_back = 1.0 - 0.45 * k * u_fx * u_backdrop * exp(-dot(b, b));

    if (u_tint.r > 0.0) {
        // A pair of silk-like caustics behind the plaque. Neither crosses the print.
        vec2 q = (P - u_gem) / f;
        float t = 0.65 * u_tau;
        vec3 lilac = vec3(0.76, 0.54, 1.0);
        vec3 light = mix(u_tint, lilac, 0.5 + 0.5 * sin(0.019 * q.x + t));
        float veil = exp(-dot(q, q) / 9200.0);
        float wave = 27.0 * sin(q.x * 0.023 + t) - 0.003 * sq(q.x);
        float silk = exp(-sq((q.y - wave) / 19.0))
                   + 0.65 * exp(-sq((q.y + wave + 34.0) / 30.0));
        vec3 aura = light * veil * (0.13 + 0.34 * silk);

        // Faceted elliptical plinth with a thin silver lip and a travelling reflection.
        vec2 e = (P - vec2(u_obj.x, u_ring_y)) / u_ring_r;
        float rho = length(e);
        float ang = atan(e.y, e.x);
        float phase = ang - t;
        float glint = pow(sq(cos(phase)), 12.0);
        vec3 crystal = mix(u_tint, lilac, 0.5 + 0.5 * cos(phase));
        float nearSide = smoothstep(-0.08, 0.08, e.y);
        float lower = length(e - vec2(0.0, 0.38));
        float wall = smoothstep(0.96, 1.04, rho) * (1.0 - smoothstep(0.96, 1.04, lower));
        float cut = abs(fract(atan(e.y - 0.19, e.x) * 3.8197186) - 0.5);
        float facets = wall * (0.16 + 0.52 * cut + 0.22 * glint);
        float lip = exp(-sq((rho - 1.0) / 0.054));
        float rim = nearSide * exp(-sq((lower - 1.0) / 0.061));
        float pool = exp(-sq(rho / 0.79));
        vec3 base = crystal * (facets + 0.21 * pool + 0.43 * rim
                    + 0.32 * exp(-sq((rho - 1.0) / 0.26)))
                  + mix(crystal, vec3(1.0), 0.68) * lip * (0.52 + 0.68 * glint);
        vec2 shadow = (P - u_shadow.xy) / u_shadow.zw;
        float occlusion = 0.48 * u_shadow_k * exp(-1.6 * dot(shadow, shadow));
        vec3 rgb = k * (0.14 * lip * crystal + u_fx * (aura + base))
                 + stars(P) * mix(crystal, vec3(1.0), 0.55);
        vec4 g = glow_layer(rgb);
        float dark = max(occlusion, max(0.72 * (1.0 - m_back), k * u_fx * wall * 0.65));
        frag = vec4(g.rgb, max(g.a, dark)) * fade;
        return;
    }

    // rays behind the object
    vec2 dr = P - u_gem;
    float r = length(dr) / f + 1e-6;
    float a = atan(dr.y, dr.x);
    float pat = pow(sq(cos(a * 7.0 + u_tau * 0.8)), 6.0) +
                0.7 * pow(sq(cos(a * 11.0 - u_tau * 1.1)), 10.0);
    float fall = exp(-r / 85.0) * smooth01(30.0, 70.0, r);
    float core = exp(-sq(r / 70.0)) * 0.35;
    vec3 rays = (pat * fall * 0.55 + core) * k * u_fx * vec3(0.55, 0.80, 1.0);

    // contact shadow under the object
    vec2 s = (P - u_shadow.xy) / u_shadow.zw;
    float m_shadow = 1.0 - 0.55 * u_shadow_k * exp(-dot(s, s) * 1.6);

    // base ring (+ halo, disc, light column, ripples)
    vec2 e = (P - vec2(u_obj.x, u_ring_y)) / u_ring_r;
    float rho = length(e);
    float ang = atan(e.y, e.x);
    float phase = u_tau * 2.2;
    float ring = exp(-sq((rho - 1.0) / 0.07)) * 1.5;
    float halo = exp(-sq((rho - 1.0) / 0.35)) * 0.85;
    float disc = rho < 1.0 ? 0.18 + 0.18 * rho : 0.0;
    float arc = 0.55 + 0.45 * pow(sq(cos(ang - phase)), 4.0) * 2.0;
    float front = 0.75 + 0.25 * sin(ang);              // nearer (bottom) half brighter
    const vec3 cyan = vec3(0.30, 0.80, 1.00);
    const vec3 white = vec3(0.85, 0.97, 1.0);
    float base_gain = mix(0.25, 1.0, u_fx);            // fx = 0 keeps a faint base
    vec3 glow = (ring * arc * front * white * 0.9 + halo * front * cyan + disc * cyan * 0.6) * base_gain;
    float above = u_ring_y - P.y;
    float column = sq(clamp(1.0 - abs(e.x) * 0.95, 0.0, 1.0)) *
                   exp(-max(above, 0.0) / (110.0 * f)) * (above > 0.0 ? 1.0 : 0.0) * 0.24;
    glow += column * cyan * u_fx;
    for (int i = 0; i < 2; i++) {
        float q = mod((phase / 2.2) / 1.4 + float(i) * 0.5, 1.0);
        float rr = 1.0 + q * 0.9;
        glow += exp(-sq((rho - rr) / 0.05)) * (1.0 - q) * (1.0 - q) * 0.9 * front * cyan * u_fx;
    }
    glow *= k;

    // compose like the prototype: ((desk * m_back + rays) * m_shadow + glow + stars)
    vec3 rgb = rays * m_shadow + glow + stars(P);
    float dark = 1.0 - m_back * m_shadow;
    vec4 g = glow_layer(rgb);
    frag = vec4(g.rgb, max(dark, g.a)) * fade;
}
