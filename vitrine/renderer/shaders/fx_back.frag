#version 330 core
// Everything behind the object (proto_v2.py frame(), in this order):
// spotlight backdrop (darken), rays, contact shadow (darken), base ring with
// halo / disc / light column / ripples, and the sparkles behind the object.
#include "fx_common.glsl"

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
