#version 330 core
// Bloom in three modes (prototype: bright = clip(buf - 0.72) * 1.8, then
// Gaussian blurs of 5 and 16 px added back as 0.7 * b1 + 0.9 * b2).
//   u_mode 0: bright pass, sampling u_src at the centre of each output texel
//   u_mode 1: separable Gaussian along u_dir (output-texel units)
//   u_mode 2: combine two blurred levels into a glow layer
//   u_mode 3: plain 2x2 average (next mip level, no bright pass)
#include "common.glsl"

in vec2 v_uv;
uniform int u_mode;
uniform sampler2D u_src;
uniform sampler2D u_src2;
uniform vec2 u_texel;       // 1 / size of u_src
uniform vec2 u_dir;         // (1, 0) or (0, 1)
uniform float u_sigma;      // in u_src texels
uniform float u_gain;       // fx
out vec4 frag;

void main() {
    if (u_mode == 0 || u_mode == 3) {
        // 2x2 average of the level above (then the bright pass for mode 0)
        vec2 h = 0.5 * u_texel;
        vec3 c = 0.25 * (texture(u_src, v_uv + vec2(-h.x, -h.y)).rgb + texture(u_src, v_uv + vec2(h.x, -h.y)).rgb +
                         texture(u_src, v_uv + vec2(-h.x, h.y)).rgb + texture(u_src, v_uv + vec2(h.x, h.y)).rgb);
        frag = vec4(u_mode == 0 ? clamp((c - 0.72) * 1.8, 0.0, 1.0) : c, 1.0);
    } else if (u_mode == 1) {
        int r = int(ceil(3.0 * u_sigma));
        vec3 acc = texture(u_src, v_uv).rgb;
        float wsum = 1.0;
        for (int i = 1; i <= 64; i++) {
            if (i > r) break;
            float w = exp(-0.5 * float(i * i) / (u_sigma * u_sigma));
            vec2 o = u_dir * u_texel * float(i);
            acc += w * (texture(u_src, v_uv + o).rgb + texture(u_src, v_uv - o).rgb);
            wsum += 2.0 * w;
        }
        frag = vec4(acc / wsum, 1.0);
    } else {
        vec3 g = (0.7 * texture(u_src, v_uv).rgb + 0.9 * texture(u_src2, v_uv).rgb) * u_gain;
        g = clamp(g, 0.0, 1.0);
        frag = vec4(g, max(g.r, max(g.g, g.b)));
    }
}
