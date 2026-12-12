#version 330 core
// Last pass: glow layers were added in colour (like the prototype's additive
// light) but blended "over" in alpha, so a pixel can end up brighter than its
// alpha. Lift alpha to the brightest channel so the image is valid
// premultiplied alpha for the layered window.
uniform sampler2D u_src;
out vec4 frag;
void main() {
    vec4 c = texelFetch(u_src, ivec2(gl_FragCoord.xy), 0);
    c.rgb = clamp(c.rgb, 0.0, 1.0);
    frag = vec4(c.rgb, max(c.a, max(c.r, max(c.g, c.b))));
}
