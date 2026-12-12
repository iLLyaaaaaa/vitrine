#version 330 core
// Card draw: everything behind the card (styles.py card_frame(), in order):
// spotlight backdrop (darken), rays (purple while charging, gold once the
// face is up), the magic circle under the card, the sparks falling in while
// charging, the contact shadow (darken).
#include "fx_common.glsl"

uniform vec2  u_obj;        // stage object centre, px
uniform vec2  u_gem;        // current card centre, px
uniform float u_ring_y;     // magic circle centre y, px
uniform float u_backdrop;   // spotlight darkening (0..~1.3 with k), already times fx and wallpaper
// rays
uniform vec3  u_ray_col;
uniform vec2  u_ray_n;      // lobe counts (7, 11) / (9, 13)
uniform float u_ray_tau;    // their phase time
uniform float u_ray_reach;  // proto px
uniform float u_ray_amp;
uniform float u_ray_k;      // strength (timeline x fx)
// magic circle
uniform vec2  u_circ_r;     // radii, px
uniform float u_circ_phase;
uniform float u_circ_k;
uniform vec3  u_circ_col;
// shadow
uniform vec4  u_shadow;     // cx, cy, rx, ry (px)
uniform float u_shadow_k;

out vec4 frag;

void main() {
    vec2 P = pix();
    float f = u_f;

    vec2 b = (P - u_obj) / (150.0 * f);
    float m_back = 1.0 - 0.45 * u_backdrop * exp(-dot(b, b));

    vec2 dr = P - u_gem;
    float r = length(dr) / f + 1e-6;
    float a = atan(dr.y, dr.x);
    float pat = pow(sq(cos(a * u_ray_n.x + u_ray_tau * 0.8)), 6.0) +
                0.7 * pow(sq(cos(a * u_ray_n.y - u_ray_tau * 1.1)), 10.0);
    float g = pat * exp(-r / u_ray_reach) * smooth01(25.0, 60.0, r) * u_ray_amp + exp(-sq(r / 70.0)) * 0.3;
    vec3 rays = g * u_ray_k * u_ray_col;

    vec2 e = (P - vec2(u_obj.x, u_ring_y)) / u_circ_r;
    float rho = length(e);
    float ang = atan(e.y, e.x);
    float front = 0.7 + 0.3 * sin(ang);                 // nearer (bottom) half brighter
    float dash = cos(ang * 16.0 + u_circ_phase * 2.0) > 0.3 ? 1.0 : 0.0;
    float ring = exp(-sq((rho - 1.0) / 0.06)) * 1.4 + exp(-sq((rho - 0.78) / 0.03)) * (0.5 + 0.5 * dash);
    float halo = exp(-sq((rho - 1.0) / 0.35)) * 0.7;
    float disc = rho < 1.0 ? 0.15 : 0.0;
    vec3 circle = (ring + halo + disc) * front * u_circ_k * u_circ_col;

    vec2 s = (P - u_shadow.xy) / u_shadow.zw;
    float m_shadow = 1.0 - 0.55 * u_shadow_k * exp(-dot(s, s) * 1.6);

    // prototype order: (desk * m_back + rays + circle + sparks) * m_shadow
    vec3 rgb = (rays + circle + stars(P)) * m_shadow;
    float dark = 1.0 - m_back * m_shadow;
    vec4 lit = glow_layer(rgb);
    frag = vec4(lit.rgb, max(dark, lit.a)) * edge_fade(P);
}
