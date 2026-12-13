#version 330 core
// Hologram: data particles rising in the beam, in front of the icon
// (2 x 2 proto px squares, additive cyan). u_star: x, y (top-left), size, intensity.
#include "fx_common.glsl"
#include "print_mask.glsl"
uniform vec3 u_col;
out vec4 frag;

void main() {
    vec2 P = pix();
    vec3 c = vec3(0.0);
    for (int i = 0; i < MAX_STARS; i++) {
        if (i >= u_nstars) break;
        vec4 s = u_star[i];
        vec2 d = P - s.xy;
        vec2 cov = clamp(min(d + 0.5, s.z - d + 0.5), 0.0, 1.0);
        c += cov.x * cov.y * s.w * u_col * 1.2;
    }
    frag = glow_layer(c) * edge_fade(P) * (1.0-print_mask(gl_FragCoord.xy));
}
