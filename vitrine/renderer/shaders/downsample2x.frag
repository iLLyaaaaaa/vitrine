#version 330 core
// Exact 2x2 box filter: the 2x supersampled object layer -> output size.
// Input and output are premultiplied, so a plain average is correct.
uniform sampler2D u_src;
out vec4 frag;
void main() {
    ivec2 p = ivec2(gl_FragCoord.xy) * 2;
    frag = 0.25 * (texelFetch(u_src, p, 0) + texelFetch(u_src, p + ivec2(1, 0), 0) +
                   texelFetch(u_src, p + ivec2(0, 1), 0) + texelFetch(u_src, p + ivec2(1, 1), 0));
}
