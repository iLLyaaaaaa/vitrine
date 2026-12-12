// Shared by the 2D effect passes. Coordinates are window pixels with the
// origin at the TOP-left (like the prototype); u_f = real px per proto px.
#include "common.glsl"

uniform vec2  u_win;      // window size, px
uniform float u_f;        // px per proto px (u / 48 * size)
uniform vec4  u_stage;    // full stage rect in window px (x0, y0, x1, y1); may exceed the window
uniform float u_fx;       // effect strength 0..1

const int MAX_STARS = 64;
uniform int   u_nstars;
uniform vec4  u_star[MAX_STARS];      // x, y (window px), size (px), intensity
uniform vec3  u_star_col[MAX_STARS];

vec2 pix() { return vec2(gl_FragCoord.x, u_win.y - gl_FragCoord.y); }

float maxc(vec3 c) { return max(c.r, max(c.g, c.b)); }

// Soft fade toward the stage edges, so a trimmed stage never shows a seam.
float edge_fade(vec2 P) {
    float band = 50.0 * u_f;
    float d = min(min(P.x - u_stage.x, u_stage.z - P.x), min(P.y - u_stage.y, u_stage.w - P.y));
    return smooth01(0.0, band, d);
}

// The prototype's four-point star (cross flare + soft core), additive.
float star_shape(vec2 d, float s) {
    float r = s * 4.0 + 2.0;
    if (abs(d.x) > r || abs(d.y) > r) return 0.0;
    float a = exp(-sq(d.x / (0.18 * s))) * exp(-abs(d.y) / s) +
              exp(-sq(d.y / (0.18 * s))) * exp(-abs(d.x) / s);
    return a + 1.2 * exp(-dot(d, d) / (0.5 * s * s));
}

vec3 stars(vec2 P) {
    vec3 c = vec3(0.0);
    for (int i = 0; i < MAX_STARS; i++) {
        if (i >= u_nstars) break;
        vec4 s = u_star[i];
        c += star_shape(P - s.xy, s.z) * u_star_col[i] * s.w;
    }
    return c;
}

// Glow (additive light) as a premultiplied layer: colour as is, alpha = its
// brightest channel. Over a dark wallpaper this is plain addition; over a
// bright one it still reads as light instead of a grey veil (plan 3.3).
vec4 glow_layer(vec3 g) {
    g = clamp(g, 0.0, 1.0);
    return vec4(g, maxc(g));
}
