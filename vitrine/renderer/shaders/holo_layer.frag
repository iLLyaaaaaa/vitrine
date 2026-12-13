#version 330 core
// Hologram: the icon layer drawn onto the stage (styles.py holo_frame(), v2):
// a short glitch (rows shifted, RGB split), faint scan lines, a bright band
// moving up, a +-2 % flicker, and while projecting, printed from the bottom
// up with a bright edge line. Rows and columns are proto px of the 220 px layer.
in vec2 v_uv;
uniform sampler2D u_src;    // premultiplied object layer
uniform float u_tau;
uniform float u_k;
uniform float u_flick;
uniform float u_reveal;     // printed from this row down; < 0: all
uniform int   u_nglitch;
uniform vec3  u_glitch[3];  // y0, height, shift
uniform float u_split;      // RGB split, proto px (0 = none)
uniform float u_scan_period;
uniform float u_scan_depth;
uniform float u_band_gain;
out vec4 frag;

const float LAYER = 220.0;

float sq(float x) { return x * x; }

void main() {
    float row = (1.0 - v_uv.y) * LAYER;
    float col = v_uv.x * LAYER;
    float sx = 0.0;
    for (int i = 0; i < 3; i++) {
        if (i >= u_nglitch) break;
        vec3 g = u_glitch[i];
        if (row >= g.x && row < g.x + g.y) sx = g.z;
    }
    vec2 uv = vec2((col - sx) / LAYER, v_uv.y);
    vec4 c = texture(u_src, uv);
    if (u_split > 0.0) {
        c.r = texture(u_src, uv - vec2(u_split / LAYER, 0.0)).r;
        c.b = texture(u_src, uv + vec2(u_split / LAYER, 0.0)).b;
    }
    // Suppress subpixel scan lines on small icons and degraded render targets.
    float detail = 1.0 - smoothstep(0.34, 0.52, fwidth(row)/u_scan_period);
    float scan = 1.0 - 0.5*u_scan_depth*detail*(1.0+sin(row*6.2831853/u_scan_period));
    float band_y = mod(u_tau * 70.0, 260.0) - 20.0;
    float band = 1.0 + u_band_gain * exp(-sq((row - band_y) / 8.0));
    vec3 rgb = c.rgb * scan * band * u_flick * u_k;
    float a = c.a * u_k;
    if (u_reveal >= 0.0) {
        float m = row >= u_reveal ? 1.0 : 0.0;
        // S6: the edge line fades once it has passed the icon's top (row ~45),
        // instead of hanging alone above it for the last part of the reveal
        float e = exp(-sq((row - u_reveal) / 2.0)) * (abs(col - 110.0) < 62.0 ? 1.0 : 0.0)
                * smoothstep(28.0, 48.0, u_reveal);
        // Keep the leading edge bright and break the unprinted side into cells.
        vec2 cell = floor(vec2(col,row)/4.0);
        float seed = fract(sin(dot(cell,vec2(31.7,93.1)))*3184.0);
        float cells = step(0.56,seed) * c.a * (1.0-m) * smoothstep(0.0,18.0,row-u_reveal+18.0);
        rgb = rgb*m + (e + 0.63*cells)*vec3(0.56,0.94,1.0)*u_k;
        a = max(a * m, e * 0.8 * u_k);
    }
    frag = vec4(min(rgb, vec3(1.0)), clamp(a, 0.0, 1.0));
}
