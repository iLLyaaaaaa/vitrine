#version 330 core
// Hologram: everything behind the icon (styles.py holo_frame(), v2, in order):
// spotlight backdrop (darken), the projector disc (darken) with its cyan rim
// and core glow, the beam widening upward, three dashed rings orbiting.
#include "fx_common.glsl"

uniform vec2  u_obj;        // object centre at rest, px
uniform float u_gy;         // object centre y with the bob, px
uniform float u_base_y;     // projector disc centre y, px
uniform vec2  u_base_r;     // disc radii, proto px
uniform float u_k;          // timeline strength
uniform float u_base_k;     // disc darkening
uniform float u_tau;
uniform float u_flick;
uniform float u_backdrop;   // spotlight darkening: k x 1.2 x fx x wallpaper
uniform vec2  u_beam_w;     // half width at the base, widening (proto px)
uniform float u_beam_above; // beam top above the object, proto px
uniform float u_beam_gain;
uniform vec3  u_rings[3];   // y offset, radius (proto px), speed
uniform float u_ring_gain;
uniform vec3  u_col;        // cyan

out vec4 frag;

void main() {
    vec2 P = pix();
    float f = u_f;
    float k = u_k;
    float cx = u_obj.x;

    vec2 b = (P - (u_obj + vec2(0.0, 20.0 * f))) / (150.0 * f);
    float m_back = 1.0 - 0.45 * u_backdrop * exp(-dot(b, b));

    // projector disc
    vec2 dd = (P - vec2(cx, u_base_y)) / (u_base_r * f);
    float rho = length(dd);
    float disc = smooth01(1.05, 0.95, rho);
    float m_disc = 1.0 - 0.75 * disc * u_base_k;
    float base_gain = mix(0.25, 1.0, u_fx);            // fx = 0 keeps a faint base
    vec3 add = (exp(-sq((rho - 1.0) / 0.08)) * 1.2 + exp(-sq(rho / 0.35)) * 1.4 +
                exp(-sq((rho - 1.0) / 0.5)) * 0.3) * k * base_gain * u_col;

    // beam: a cone widening upward with soft streaks
    float top_y = u_gy - u_beam_above * f;
    float hh = clamp((u_base_y - P.y) / max(1.0, u_base_y - top_y), 0.0, 1.0);
    float inb = (P.y <= u_base_y && P.y >= top_y - 10.0 * f) ? 1.0 : 0.0;
    float wdt = (u_beam_w.x + u_beam_w.y * hh) * f;
    float xo = (P.x - cx) / f;
    float xr = abs(P.x - cx) / wdt;
    float streak = 0.75 + 0.25 * sin(xo * 0.45 + u_tau * 3.0) * sin(xo * 0.17 - u_tau * 2.0);
    float beam = pow(clamp(1.0 - xr, 0.0, 1.0), 1.6) * streak * (0.35 + 0.65 * (1.0 - hh)) *
                 smooth01(top_y - 10.0 * f, top_y + 30.0 * f, P.y) * inb;
    add += beam * u_beam_gain * k * u_flick * u_fx * u_col;

    // dashed rings
    for (int j = 0; j < 3; j++) {
        vec3 r = u_rings[j];
        vec2 e = vec2((P.x - cx) / (r.y * f), (P.y - (u_gy + r.x * f)) / (r.y * 0.18 * f));
        float rh = length(e);
        float an = atan(e.y, e.x);
        float dash = cos(an * (10.0 + float(j) * 4.0) + u_tau * r.z * 2.0) > 0.2 ? 1.0 : 0.0;
        float frontness = 0.5 + 0.5 * sin(an);
        add += exp(-sq((rh - 1.0) / 0.035)) * dash * (0.25 + 0.6 * frontness) * k * u_ring_gain * u_fx * u_col;
    }

    float dark = 1.0 - m_back * m_disc;
    vec4 g = glow_layer(add);
    frag = vec4(g.rgb, max(dark, g.a)) * edge_fade(P);
}
