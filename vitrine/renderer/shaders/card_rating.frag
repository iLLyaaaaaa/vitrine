#version 330 core
// Card draw: the rating stars above the card (drawn after bloom, like
// the prototype): gold gradient five-point stars with a light outline,
// premultiplied "over".
#include "fx_common.glsl"

uniform int  u_nrating;
uniform vec3 u_tint;
uniform vec4 u_rating[6];   // x, y (window px), size (px, already times the pop scale), 0

// Five-point star distance (Inigo Quilez), point up in +y.
float sd_star5(vec2 p, float r, float rf) {
    const vec2 k1 = vec2(0.809016994375, -0.587785252292);
    const vec2 k2 = vec2(-k1.x, k1.y);
    p.x = abs(p.x);
    p -= 2.0 * max(dot(k1, p), 0.0) * k1;
    p -= 2.0 * max(dot(k2, p), 0.0) * k2;
    p.x = abs(p.x);
    p.y -= r;
    vec2 ba = rf * vec2(-k1.y, k1.x) - vec2(0.0, 1.0);
    float h = clamp(dot(p, ba) / dot(ba, ba), 0.0, r);
    return length(p - ba * h) * sign(p.y * ba.x - p.x * ba.y);
}

out vec4 frag;

void main() {
    vec2 P = pix();
    vec4 acc = vec4(0.0);
    for (int i = 0; i < 6; i++) {
        if (i >= u_nrating) break;
        vec4 s = u_rating[i];
        float size = s.z;
        if (size < 1.0) continue;
        vec2 d = P - s.xy;
        d.y -= 0.03 * size;                         // the prototype's star sits a little low
        if (abs(d.x) > size || abs(d.y) > size) continue;
        float sd = sd_star5(vec2(d.x, -d.y), 0.48 * size, 0.42);
        float cover = clamp(0.5 - sd, 0.0, 1.0);    // 1 px antialiasing
        if (cover <= 0.0) continue;
        float t = clamp(d.y / size + 0.5, 0.0, 1.0);
        vec3 fill = mix(mix(u_tint, vec3(1.0), 0.73), u_tint * 0.82, t);
        float line = max(1.0, size / 24.0);
        float edge = clamp(sd + line + 0.5, 0.0, 1.0);   // outline band just inside the edge
        vec3 col = mix(fill, vec3(1.0, 1.0, 0.94), edge);
        vec4 src = vec4(col * cover, cover);
        acc = src + acc * (1.0 - src.a);
    }
    frag = acc;
}
