#version 330 core
// Ray-marched icon object (gem style), ported from proto_v2.py render_gem().
//
// World space: the icon's content spans [-1, 1] in x/y (+y up), thickness in z,
// camera on +z at distance u_camd looking at the origin.
// Icon space (S2): the 256 px image spans [-1, 1], +y DOWN; q = (x, -y) * u_k.
#include "common.glsl"

uniform vec2  u_res;        // target size in px (the 2x layer)
uniform float u_vw;         // half view width at the object plane (world units)
uniform float u_camd;       // camera distance
uniform float u_yaw;
uniform float u_tilt;

uniform int   u_kind;       // 0 = analytic rounded box, 1 = distance-field texture
uniform vec4  u_box;        // cx, cy, hx, hy  (icon space)
uniform float u_box_r;      // corner radius   (icon space)
uniform float u_k;          // icon units per world unit
uniform float u_ht;         // half thickness  (world)
uniform float u_eb;         // bevel radius    (world)
uniform float u_step;       // ray step factor (1 for exact SDFs)

uniform sampler2D u_icon;   // premultiplied linear RGBA, mipmapped
uniform sampler2D u_sdf;    // signed distance, icon units (R16F)
uniform vec3  u_edge;       // fallback edge colour, linear

uniform float u_sweep;      // glint band position; < -9 = off
uniform float u_sweep_gain; // effect strength for the glint band
uniform float u_zoom;       // object scale in the layer (pop: icon size -> 1)

out vec4 frag;

// ------------------------------------------------------------ 2D shape
float sd_round_box(vec2 q) {
    vec2 h = u_box.zw;
    vec2 d = abs(q - u_box.xy) - (h - u_box_r);
    return length(max(d, 0.0)) + min(max(d.x, d.y), 0.0) - u_box_r;
}

// Cubic B-spline filtered fetch (4 bilinear taps): C2-smooth distances, so the
// bevel normals show no texel grid.
float sdf_texel_bspline(vec2 uv) {
    vec2 size = vec2(textureSize(u_sdf, 0));
    vec2 st = uv * size - 0.5;
    vec2 i = floor(st);
    vec2 f = st - i;
    vec2 f2 = f * f, f3 = f2 * f;
    vec2 w0 = (1.0 - 3.0 * f + 3.0 * f2 - f3) / 6.0;
    vec2 w1 = (4.0 - 6.0 * f2 + 3.0 * f3) / 6.0;
    vec2 w2 = (1.0 + 3.0 * f + 3.0 * f2 - 3.0 * f3) / 6.0;
    vec2 w3 = f3 / 6.0;
    vec2 g0 = w0 + w1, g1 = w2 + w3;
    vec2 p0 = (i - 1.0 + w1 / g0 + 0.5) / size;
    vec2 p1 = (i + 1.0 + w3 / g1 + 0.5) / size;
    float a = texture(u_sdf, vec2(p0.x, p0.y)).r;
    float b = texture(u_sdf, vec2(p1.x, p0.y)).r;
    float c = texture(u_sdf, vec2(p0.x, p1.y)).r;
    float d = texture(u_sdf, vec2(p1.x, p1.y)).r;
    return g0.y * (g0.x * a + g1.x * b) + g1.y * (g0.x * c + g1.x * d);
}

float sd_texture(vec2 q) {
    vec2 qc = clamp(q, -0.995, 0.995);
    float out_d = length(q - qc);                  // distance to the texture's square
    float d = sdf_texel_bspline(qc * 0.5 + 0.5);
    // both terms are lower bounds of the true distance outside the square
    return out_d > 0.0 ? max(out_d, d - out_d) : d;
}

float sd2(vec2 q) {
    return u_kind == 0 ? sd_round_box(q) : sd_texture(q);
}

// ------------------------------------------------------------ 3D shape
// Rounded extrusion: the outline at z = 0 is exactly the 2D shape; edges are
// rounded with radius u_eb (same as the prototype's rounded box formula).
float map(vec3 p) {
    vec2 q = vec2(p.x, -p.y) * u_k;
    float d2 = sd2(q) / u_k;
    vec2 w = vec2(d2 + u_eb, abs(p.z) - (u_ht - u_eb));
    return min(max(w.x, w.y), 0.0) + length(max(w, 0.0)) - u_eb;
}

vec3 calc_normal(vec3 p) {
    const float h = 1e-3;
    const vec2 k = vec2(1.0, -1.0);
    return normalize(k.xyy * map(p + k.xyy * h) + k.yyx * map(p + k.yyx * h) +
                     k.yxy * map(p + k.yxy * h) + k.xxx * map(p + k.xxx * h));
}

vec4 icon_tex(vec2 uv) { return texture(u_icon, clamp(uv, 0.0, 1.0)); }

// Colour just inside the outline, for the metal sides.
vec3 edge_colour(vec3 p, vec2 uvf) {
    vec2 uv;
    if (u_kind == 0) {
        vec2 c = u_box.xy * 0.5 + 0.5;            // shrink toward the centre (prototype)
        uv = c + (uvf - c) * 0.92;
    } else {                                       // step inward along the outline normal
        vec2 q = vec2(p.x, -p.y) * u_k;
        const float e = 0.01;
        vec2 g = vec2(sd2(q + vec2(e, 0.0)) - sd2(q - vec2(e, 0.0)),
                      sd2(q + vec2(0.0, e)) - sd2(q - vec2(0.0, e)));
        q -= normalize(g + 1e-6) * 0.08;
        uv = q * 0.5 + 0.5;
    }
    vec4 t = icon_tex(uv);
    return t.rgb + (1.0 - t.a) * u_edge;
}

void main() {
    vec2 uv = gl_FragCoord.xy / u_res * 2.0 - 1.0;            // +y up
    // zooming the view instead of resizing the image keeps a small object sharp
    vec3 dw = normalize(vec3(uv * (u_vw / u_zoom) / u_camd, -1.0));

    float cy = cos(u_yaw), sy = sin(u_yaw), ct = cos(u_tilt), st = sin(u_tilt);
    mat3 Ry = mat3(cy, 0.0, -sy, 0.0, 1.0, 0.0, sy, 0.0, cy);  // columns
    mat3 Rx = mat3(1.0, 0.0, 0.0, 0.0, ct, st, 0.0, -st, ct);
    mat3 R = Rx * Ry;
    mat3 RT = transpose(R);

    vec3 o = RT * vec3(0.0, 0.0, u_camd);
    vec3 d = RT * dw;

    // bounding sphere
    float b = dot(o, d);
    float disc = b * b - (dot(o, o) - 1.45 * 1.45);
    if (disc <= 0.0) discard;
    float root = sqrt(disc);
    float t = -b - root, tmax = -b + root;
    bool hit = false;
    for (int i = 0; i < 90; i++) {
        float dist = map(o + d * t);
        if (dist < 4e-4) { hit = true; break; }
        t += dist * u_step;
        if (t >= tmax) break;
    }
    if (!hit) discard;

    vec3 p = o + d * t;
    vec3 n = calc_normal(p);
    vec3 v = -d;
    float nv = clamp(dot(n, v), 0.0, 1.0);
    vec3 r = 2.0 * nv * n - v;
    vec3 r_w = R * r;
    vec3 L = RT * normalize(vec3(-0.55, 0.75, 0.75));
    vec3 L2 = RT * normalize(vec3(0.8, -0.1, 0.6));
    float diff = clamp(dot(n, L), 0.0, 1.0);
    float diff2 = clamp(dot(n, L2), 0.0, 1.0);
    vec3 hv = normalize(v + L);
    float spec = pow(clamp(dot(n, hv), 0.0, 1.0), 90.0);
    float wf = smooth01(0.80, 0.97, n.z);
    float wb = smooth01(0.80, 0.97, -n.z);
    float ws = 1.0 - wf - wb;

    float uf = (p.x * u_k + 1.0) * 0.5;
    float vf = (1.0 - p.y * u_k) * 0.5;
    // Back face: the prototype mirrors it so the icon reads correctly from behind.
    // That only fits symmetric outlines; a distance-field shape keeps its own
    // outline on the back, so it shows the icon as seen through glass instead.
    float ub = u_kind == 0 ? (1.0 - p.x * u_k) * 0.5 : uf;
    vec4 tf = icon_tex(vec2(uf, vf));
    vec4 tb = icon_tex(vec2(ub, vf));
    vec3 edge = edge_colour(p, vec2(uf, vf));

    float F = 0.05 + 0.95 * pow(1.0 - nv, 5.0);
    vec3 E = env(r_w);
    float lit = 0.30 + 0.95 * diff + 0.25 * diff2;
    vec3 front = tf.rgb * lit + tf.rgb * 0.12 + F * 0.9 * E + spec * 2.0;
    vec3 back = tb.rgb * 0.75 * lit + F * 0.9 * E + spec * 2.0;
    vec3 metal = edge * 0.55 + 0.45 * vec3(0.9, 0.92, 1.0);
    vec3 side = metal * E * (0.35 + 0.65 * F) * 1.1 + edge * (0.10 + 0.35 * diff) + spec * 3.0;
    vec3 c = front * wf + back * wb + side * ws;

    if (u_sweep > -9.0) {                                      // diagonal glint across the faces
        float s = p.x * 0.7 + p.y * 0.7;
        float band = exp(-sq((s - u_sweep) / 0.14)) * 1.6 +
                     exp(-sq((s - u_sweep - 0.3) / 0.04)) * 1.2;
        c += band * (wf + wb) * u_sweep_gain;
    }
    frag = vec4(lin2srgb(tonemap(c)), 1.0);                   // opaque hit: premultiplied == straight
}
