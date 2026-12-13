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

uniform int u_variant;
uniform float u_scan_y;
out vec4 frag;

// Segments are softened in screen space to avoid shimmer on small icons.
float line(float x, float width) {
    return exp(-sq(x/max(width,0.78/u_f)));
}

vec3 display(vec2 p) {
    float enter = smoothstep(0.08,0.68,u_tau);
    float t = u_tau;
    float r = length(p);
    float a = atan(p.y,p.x);
    vec2 q = abs(p);
    vec3 pale = mix(u_col,vec3(1.0),0.53);
    vec3 light = vec3(0.0);
    if (u_variant == 0) {
        // Radar dial, two rotating sweeps and illuminated index marks.
        float arc = smoothstep(0.18,0.44,abs(cos(a)));
        float sweep = pow(sq(cos(a-1.1*t)),9.0);
        float tick = smoothstep(0.52,0.78,cos(72.0*a));
        float major = smoothstep(0.60,0.85,cos(12.0*a));
        float scale = line(r-106.0,2.8+3.0*major)*tick;
        light = arc*(u_col*(0.54*line(r-98.0,1.1)+0.62*scale
              + sweep*0.38*line(r-97.0,16.0)) + pale*line(r-114.0,1.6)*sweep);
    } else if (u_variant == 1) {
        // Lock-on corners close in as projection completes.
        vec2 d = q-vec2(98.0,87.0)-18.0*(1.0-enter);
        float bracket = line(max(d.x,d.y),1.5)*smoothstep(-31.0,-28.0,min(d.x,d.y));
        float tick = line(mod(p.y+3.0,6.0)-3.0,0.82)*line(q.x-112.0,4.0);
        float cursor = line(p.y-55.0*sin(t*1.7),2.0)*line(q.x-112.0,9.0);
        light = pale*(bracket+cursor) + u_col*(0.56*tick*smooth01(56.0,49.0,q.y)
              + 0.4*line(max(d.x,d.y)+7.0,1.0)*smoothstep(-25.0,-22.0,min(d.x,d.y)));
    } else {
        // Hexagonal enclosure and a fine honeycomb field.
        float h = max(q.y,dot(q,vec2(0.8660254,0.5)));
        vec2 cell = vec2(14.0,24.2487);
        vec2 s = abs(mod(p,cell)-cell*0.5);
        vec2 b = abs(mod(p+cell*0.5,cell)-cell*0.5);
        vec2 hex = dot(s,s)<dot(b,b) ? s : b;
        float grid = line(max(hex.x,dot(hex,vec2(0.5,0.8660254)))-7.0,0.72);
        float wave = 0.5+0.5*cos(a*6.0-1.4*t);
        light = u_col*(0.63*line(h-97.0,1.3)+grid*(0.08+0.34*wave)*line(h-90.0,16.0))
              + pale*line(h-103.0,1.4)*smoothstep(0.54,0.77,wave);
    }
    // Side rails follow the print edge, then collapse to a pair of data meters.
    float y = p.y-u_scan_y;
    float scanning = smoothstep(-95.0,-72.0,u_scan_y)*(1.0-smoothstep(73.0,96.0,u_scan_y));
    light += pale*scanning*line(y,1.3)*smooth01(112.0,82.0,q.x);
    light += u_col*scanning*star_shape(vec2(q.x-86.0,y),6.0);
    float meter = floor((p.y+30.0)/5.0);
    float level = 4.0+10.0*sq(sin(1.7*t+0.48*meter));
    float bars = line(mod(p.y,5.0)-2.5,1.1)*smooth01(32.0,28.0,q.y)
               * smoothstep(121.0,123.0,q.x)*smooth01(124.0+level,122.0+level,q.x);
    return enter*(light+u_col*bars*0.77);
}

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

    // Stacked projector with a recessed iris and running edge lights.
    float lower = length(dd-vec2(0.0,0.59));
    float wall = smoothstep(0.93,1.03,rho)*smooth01(1.08,0.97,lower);
    float az = atan(dd.y,dd.x);
    float iris = line((rho-0.60)*15.0,1.1)*(0.54+0.46*cos(12.0*az-2.6*u_tau));
    float leds = smoothstep(-0.1,0.35,cos(32.0*az+1.7*u_tau));
    add += k*u_fx*(u_col*(iris+0.64*line((lower-1.0)*15.0,1.1)
           + wall*(0.12+0.46*leds)) + vec3(0.56,0.75,1.0)*line((rho-0.31)*15.0,1.1));
    m_disc *= 1.0-0.90*wall*k*u_fx;
    add += display((P-vec2(cx,u_gy))/f)*k*u_fx;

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
    float shafts = line((xr-0.92)*wdt/f,1.4)*smooth01(0.99,0.48,hh)*inb;
    add += (beam*u_beam_gain + 0.34*shafts)*k*u_flick*u_fx*u_col;

    // dashed rings
    for (int j = 0; j < 3; j++) {
        vec3 r = u_rings[j];
        vec2 e = vec2((P.x - cx) / (r.y * f), (P.y - (u_gy + r.x * f)) / (r.y * 0.18 * f));
        float rh = length(e);
        float an = atan(e.y, e.x);
        float dash = smoothstep(0.04,0.32,cos(an*(10.0+float(j)*4.0)+u_tau*r.z*2.0));
        float frontness = 0.5 + 0.5 * sin(an);
        add += exp(-sq((rh - 1.0) / 0.035)) * dash * (0.25 + 0.6 * frontness) * k * u_ring_gain * u_fx * u_col;
    }

    float dark = 1.0 - m_back * m_disc;
    vec4 g = glow_layer(add);
    frag = vec4(g.rgb, max(dark, g.a)) * edge_fade(P);
}
