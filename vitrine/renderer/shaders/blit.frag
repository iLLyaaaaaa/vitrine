#version 330 core
// Draw a premultiplied texture into the current viewport, times an opacity.
in vec2 v_uv;
uniform sampler2D u_src;
uniform float u_opacity;
out vec4 frag;
void main() {
    frag = texture(u_src, v_uv) * u_opacity;
}
