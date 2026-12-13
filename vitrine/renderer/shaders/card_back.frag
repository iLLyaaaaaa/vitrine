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

uniform int u_rank;
uniform float u_reveal;     // elapsed time since the flip, negative while charging
out vec4 frag;

// Art Deco fan of tapered gold feathers, opening in sequence from the card.
vec3 wings(vec2 p, float t) {
    p.x = abs(p.x);
    if (p.x < 30.0 || p.x > 168.0 || abs(p.y) > 96.0) return vec3(0.0);
    vec3 light = vec3(0.0);
    for (int i = 0; i < 5; ++i) {
        float j = float(i);
        float openWing = smoothstep(0.04*j,0.36+0.04*j,t);
        float lengthPx = (116.0-11.0*j)*openWing;
        float x = (p.x-41.0)/max(1.0,lengthPx);
        if (x < 0.0 || x > 1.0) continue;
        float y = p.y - (j*8.0-12.0) + (59.0-18.0*j)*x + 9.0*x*(1.0-x)
                + 2.6*x*sin(2.1*t-0.38*j);
        float span = 7.0*min(1.0,3.0*(1.0-x))*(0.42+0.58*x);
        float d = abs(y)-span;
        float rim = exp(-sq(d/1.1));
        float core = smoothstep(-1.0,1.0,-d);
        float glint = exp(-sq((x-fract(t*0.37)*1.6+0.3)/0.12));
        vec3 feather = u_rank == 4 ? vec3(1.0,0.68,0.22) : mix(u_ray_col,vec3(0.36,0.91,1.0),x);
        if (u_rank == 6) feather = 0.64 + 0.36*cos(5.0*x + j*0.91 - t*2.0 + vec3(0,2.09,4.19));
        light += openWing * (feather*(0.87*rim+0.22*core)
               + vec3(1.0,0.94,0.66)*core*(0.60*glint+0.32*exp(-sq(y/1.55))));
    }
    return light;
}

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
    vec3 rays = g * u_ray_k * u_ray_col * (u_reveal < 0.0 ? 0.85 : 0.58);
    if (u_reveal >= 0.0) {
        float t = u_reveal;
        float show = smoothstep(0.0,0.44,t);
        if (u_rank == 3) {
            // Ice shards suspended on both sides of the card.
            vec2 q = vec2(abs(dr.x),dr.y)/f;
            for (int i=0; i<3; ++i) {
                float j = float(i)-1.0;
                vec2 d = q-vec2(98.0-16.0*abs(j),j*35.0+4.0*sin(t*2.0+j));
                float cut = abs(d.x)+0.48*abs(d.y);
                rays += u_ray_col*show*u_ray_k*(exp(-sq((cut-7.0)/1.3))+0.38*exp(-sq(cut/8.0)));
            }
        } else {
            rays += wings(dr/f,t)*u_ray_k;
        }
        if (u_rank >= 5) {
            // Counter-rotating halo and twelve scintillating jewels.
            float phase = a-0.32*t;
            float ring = (108.0+6.0*cos(12.0*phase))*show;
            float jewel = abs(r-ring)+0.47*abs(sin(6.0*phase))*32.0;
            float lace = exp(-sq((r-ring)/1.3)) + 0.56*exp(-sq((r-118.0*show)/1.7));
            float clearStars = smoothstep(72.0,91.0,abs(dr.x/f)) + smoothstep(-92.0,-75.0,dr.y/f);
            rays += min(clearStars,1.0)*show*u_ray_k*(u_ray_col*lace*0.82 + vec3(1.0,0.81,0.5)*exp(-sq(jewel/5.3)));
        }
        if (u_rank == 6) {
            // Six aurora streamers curling around the outer halo.
            float wave = 6.0*a + 0.047*r - 1.7*t;
            vec3 colour = 0.60+0.40*cos(a*2.0-t+vec3(0,2.094,4.189));
            rays += (0.30+0.70*smoothstep(-126.0,-85.0,dr.y/f))*show*u_ray_k*colour*exp(-sq((r-129.0)/27.0))
                    *(0.14+0.76*pow(sq(cos(wave*0.5)),6.0));
        }
    }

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
