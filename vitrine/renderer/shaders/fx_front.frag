#version 330 core
// In front of the object: the front sparkles and the corner glint.
// Drawn with premultiplied "over" blending onto the stage.
#include "fx_common.glsl"

out vec4 frag;

void main() {
    vec2 P = pix();
    frag = glow_layer(stars(P)) * edge_fade(P);
}
