#version 330 core
// Ray-marched card (card draw style), ported from docs/prototype/styles.py
// render_card(): a thin rounded slab, the card face on +z, the fixed back on
// -z (sampled mirrored so it reads from behind), gold sides, rainbow foil on
// the face, a diagonal glint band.
//
// World: the card spans [-u_half.x, u_half.x] x [-u_half.y, u_half.y], +y up,
// thickness in z; camera on +z at u_camd looking at the origin.
#include "common.glsl"

uniform vec2  u_res;        // target size in px (the 2x layer)
uniform float u_vw;         // half view width at the card plane (world)
uniform float u_camd;
uniform float u_yaw;
uniform float u_tilt;
uniform float u_zoom;       // card scale in the layer (pop: icon size -> 1)
uniform vec2  u_half;       // half width, half height (world)
uniform float u_ht;         // half thickness
uniform float u_rc;         // corner radius
uniform float u_e;          // edge rounding
uniform sampler2D u_front;  // linear rgb, alpha = foil weight
uniform sampler2D u_back;
uniform vec3  u_gold;       // side colour, linear
uniform float u_irid;       // foil strength
uniform float u_sweep;      // glint band position; < -9 = off
uniform float u_sweep_gain;

out vec4 frag;

float map(vec3 p) {
    vec2 q = abs(p.xy) - (u_half - u_e) + (u_rc - u_e);
    float d2 = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - (u_rc - u_e);
    float wz = abs(p.z) - (u_ht - u_e);
    vec2 m = max(vec2(d2, wz), 0.0);
    return min(max(d2, wz), 0.0) + length(m) - u_e;
}

vec3 calc_normal(vec3 p) {
    const float h = 1e-3;
    const vec2 k = vec2(1.0, -1.0);
    return normalize(k.xyy * map(p + k.xyy * h) + k.yyx * map(p + k.yyx * h) +
                     k.yxy * map(p + k.yxy * h) + k.xxx * map(p + k.xxx * h));
}

vec3 hue(float x) {
    x = fract(x);
    return clamp(vec3(abs(x * 6.0 - 3.0) - 1.0, 2.0 - abs(x * 6.0 - 2.0), 2.0 - abs(x * 6.0 - 4.0)), 0.0, 1.0);
}

void main() {
    vec2 uv = gl_FragCoord.xy / u_res * 2.0 - 1.0;            // +y up
    vec3 dw = normalize(vec3(uv * (u_vw / u_zoom) / u_camd, -1.0));

    float cy = cos(u_yaw), sy = sin(u_yaw), ct = cos(u_tilt), st = sin(u_tilt);
    mat3 Ry = mat3(cy, 0.0, -sy, 0.0, 1.0, 0.0, sy, 0.0, cy);
    mat3 Rx = mat3(1.0, 0.0, 0.0, 0.0, ct, st, 0.0, -st, ct);
    mat3 R = Rx * Ry;
    mat3 RT = transpose(R);
    vec3 o = RT * vec3(0.0, 0.0, u_camd);
    vec3 d = RT * dw;

    float rb = length(u_half) + u_ht + 0.05;
    float b = dot(o, d);
    float disc = b * b - (dot(o, o) - rb * rb);
    if (disc <= 0.0) discard;
    float root = sqrt(disc);
    float t = -b - root, tmax = -b + root;
    bool hit = false;
    for (int i = 0; i < 90; i++) {
        float dist = map(o + d * t);
        if (dist < 4e-4) { hit = true; break; }
        t += dist;
        if (t >= tmax) break;
    }
    if (!hit) discard;

    vec3 p = o + d * t;
    vec3 n = calc_normal(p);
    vec3 v = -d;
    float nv = clamp(dot(n, v), 0.0, 1.0);
    vec3 r_w = R * (2.0 * nv * n - v);
    vec3 L = RT * normalize(vec3(-0.55, 0.75, 0.75));
    float diff = clamp(dot(n, L), 0.0, 1.0);
    vec3 hv = normalize(v + L);
    float spec = pow(clamp(dot(n, hv), 0.0, 1.0), 80.0);
    float wf = smooth01(0.80, 0.97, n.z);
    float wb = smooth01(0.80, 0.97, -n.z);
    float ws = 1.0 - wf - wb;

    float u = (p.x / u_half.x + 1.0) * 0.5;
    float vv = (1.0 - p.y / u_half.y) * 0.5;
    vec4 tf = texture(u_front, clamp(vec2(u, vv), 0.0, 1.0));
    vec4 tb = texture(u_back, clamp(vec2(1.0 - u, vv), 0.0, 1.0));
    vec3 E = env(r_w);
    float F = 0.05 + 0.95 * pow(1.0 - nv, 5.0);
    float light = 0.28 + 0.62 * diff;
    vec3 irid = hue(u * 0.8 + vv * 0.6 + nv * 2.0 + u_yaw * 0.5) * u_irid * tf.a;
    float tmean = (tf.r + tf.g + tf.b) / 3.0;
    vec3 front = tf.rgb * (light + 0.06) + tf.a * (F * E * 0.8 + spec * 1.8)
               + irid * (0.5 + 0.5 * tmean);
    vec3 back = tb.rgb * light + F * E * 0.8 + spec * 1.8;
    vec3 side = u_gold * E * (0.5 + 0.5 * F) + u_gold * 0.25 * diff + spec * 3.0;
    vec3 c = front * wf + back * wb + side * ws;
    if (u_sweep > -9.0) {
        float s = p.x * 0.6 + p.y * 0.8;
        float band = exp(-sq((s - u_sweep) / 0.13)) * 0.7 + exp(-sq((s - u_sweep - 0.28) / 0.04)) * 0.6;
        c += band * u_sweep_gain * (wf * tf.a + wb);
    }
    // Keep the icon and the ink out of the filmic curve as well as the foil.
    vec3 printColour = tf.rgb * (0.94 + 0.06*diff);
    frag = vec4(lin2srgb(mix(tonemap(c), printColour, wf*(1.0-tf.a))), 1.0);
}
