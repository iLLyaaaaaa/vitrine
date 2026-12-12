#version 330 core
// In front of the object: the front sparkles and the corner glint.
// Drawn with premultiplied "over" blending onto the stage. Where they cross
// the printed icon (acrylic look) they are dimmed, so the icon stays readable.
#include "fx_common.glsl"
#include "print_mask.glsl"
uniform float u_on_print;     // how much of a sparkle shows over the print

out vec4 frag;

void main() {
    vec2 P = pix();
    float keep = 1.0 - (1.0 - u_on_print) * print_mask(gl_FragCoord.xy);
    frag = glow_layer(stars(P)) * edge_fade(P) * keep;
}
