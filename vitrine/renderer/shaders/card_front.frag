#version 330 core
// Card draw: in front of the card. The flip's white flash (kept around the
// card: a 85 proto px Gaussian, gone in ~0.2 s), the expanding shockwave
// ring, confetti and the corner glint. Added as light.
#include "fx_common.glsl"
#include "print_mask.glsl"

uniform vec2  u_gem;        // card centre, px
uniform float u_burst;      // s since the burst; < 0 = none
uniform float u_burst_k;    // strength (timeline x fx)

out vec4 frag;

void main() {
    vec2 P = pix();
    vec3 c = stars(P);
    if (u_burst >= 0.0 && u_burst < 1.2) {
        float r = length(P - u_gem) / u_f;
        float flash = exp(-sq(r / 85.0)) * exp(-u_burst / 0.07);
        c += flash * vec3(1.0, 0.95, 0.8) * u_burst_k;
        float sr = 30.0 + u_burst * 320.0;
        c += exp(-sq((r - sr) / 10.0)) * pow(1.0 - u_burst / 1.2, 1.5) * 1.2 * vec3(1.0, 0.85, 0.5) * u_burst_k;
    }
    // Flash at the edge-on instant, then keep confetti outside the opaque card.
    frag = glow_layer(c) * edge_fade(P) * (1.0 - print_mask(gl_FragCoord.xy));
}
