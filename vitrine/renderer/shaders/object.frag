#version 330 core
// Ray-marched icon object (gem style), ported from proto_v2.py render_gem().
//
// World space: the icon's content spans [-1, 1] in x/y (+y up), thickness in z,
// camera on +z at distance u_camd looking at the origin.
// Icon space (S2): the 256 px image spans [-1, 1], +y DOWN; q = (x, -y) * u_k.
//
// Two looks (u_look):
//   0 prototype: a thick metal-rimmed badge, the icon lit like the rest of it.
//   1 acrylic:   a thin clear plaque. The icon is printed on the flat face and
//                lit softly and evenly so it stays readable; around it a clear
//                border (u_margin) with a fully rounded rim carries all the
//                shine: reflections, the key highlight, the glint band and an
//                edge glow in the icon's own colour, like edge-lit acrylic.
//                Glass alpha stays <= GLASS_MAX; only the print reaches 1,
//                so later passes can tell the print from the glass.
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
uniform vec3  u_tint;       // black disables the prism trim
uniform vec3  u_edge;       // fallback edge colour, linear
uniform sampler2D u_label;  // the item's name over the icon (premultiplied linear), same uv
uniform int   u_label_on;   // 0 none, 1 distance field, 2 box (see main)
uniform float u_label_cu;   // the name's horizontal centre, texture u

uniform float u_sweep;      // glint band position; < -9 = off
uniform float u_sweep_gain; // effect strength for the glint band
uniform float u_zoom;       // object scale in the layer (pop: icon size -> 1)
uniform int   u_look;       // 0 = prototype badge, 1 = acrylic plaque, 2 = hologram (S6)
uniform float u_margin;     // clear border around the icon outline, world (acrylic)
uniform float u_bound;      // bounding sphere radius, world

const float GLASS_MAX = 0.88;   // keep in step with object.GLASS_MAX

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
    // Outside the square: the shape lies inside it, so for any shape point s,
    // |q - s|^2 >= |q - qc|^2 + |qc - s|^2 (qc is q's projection on the square).
    // A tight lower bound, safe to march and to offset (the acrylic margin).
    return out_d > 0.0 ? sqrt(out_d * out_d + sq(max(d, 0.0))) : d;
}

float sd2(vec2 q) {
    return u_kind == 0 ? sd_round_box(q) : sd_texture(q);
}

// ------------------------------------------------------------ 3D shape
// Rounded extrusion: the outline at z = 0 is exactly the 2D shape; edges are
// rounded with radius u_eb (same as the prototype's rounded box formula).
float map(vec3 p) {
    vec2 q = vec2(p.x, -p.y) * u_k;
    float d2 = sd2(q) / u_k - u_margin;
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

// Colour just inside the icon's outline, for the metal sides / the glowing rim.
vec3 edge_colour(vec3 p, vec2 uvf) {
    vec2 uv;
    if (u_kind == 0 && u_look == 0) {
        vec2 c = u_box.xy * 0.5 + 0.5;            // shrink toward the centre (prototype)
        uv = c + (uvf - c) * 0.92;
    } else {                                       // step inward along the outline normal
        vec2 q = vec2(p.x, -p.y) * u_k;
        const float e = 0.01;
        vec2 g = vec2(sd2(q + vec2(e, 0.0)) - sd2(q - vec2(e, 0.0)),
                      sd2(q + vec2(0.0, e)) - sd2(q - vec2(0.0, e)));
        q -= normalize(g + 1e-6) * (0.08 + u_margin * u_k);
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
    float disc = b * b - (dot(o, o) - u_bound * u_bound);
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
    // The name, printed over the icon, front and back, always reading the
    // right way round. Front: plain uv. A box's back already samples mirrored
    // uv (ub), which reads normally from behind, so the name uses ub too. A
    // distance-field back shows the icon as through glass (plain uv, a mirror
    // image from behind); there the name alone is mirrored about its own
    // centre, so it reads normally and stays over the same part of the icon.
    // The icon's alpha clips the name to the outline on both faces.
    if (u_label_on > 0) {
        vec4 lf = texture(u_label, clamp(vec2(uf, vf), 0.0, 1.0)) * tf.a;
        tf = lf + tf * (1.0 - lf.a);
        float lu = u_label_on == 2 ? ub : 2.0 * u_label_cu - uf;
        vec4 lb = texture(u_label, clamp(vec2(lu, vf), 0.0, 1.0)) * tb.a;
        tb = lb + tb * (1.0 - lb.a);
    }
    vec3 edge = edge_colour(p, vec2(uf, vf));

    float F = 0.05 + 0.95 * pow(1.0 - nv, 5.0);
    vec3 E = env(r_w);
    float band = 0.0;
    if (u_sweep > -9.0) {                                      // diagonal glint band
        float s = p.x * 0.7 + p.y * 0.7;
        band = (exp(-sq((s - u_sweep) / 0.14)) * 1.6 +
                exp(-sq((s - u_sweep - 0.3) / 0.04)) * 1.2) * u_sweep_gain;
    }

    if (u_look == 2) {
        // -- hologram (styles.py render_holo, v2): the icon's own colours x 0.55
        // with a light cyan tint, nearly opaque; cyan sides, rim and edge line
        const vec3 cyan = vec3(0.25, 0.85, 1.0);
        vec4 t = n.z >= 0.0 ? tf : tb;
        float lum = dot(t.rgb, vec3(0.3, 0.55, 0.15));
        vec3 face = t.rgb * 0.55 + cyan * (0.07 + 0.25 * lum);
        float rim = pow(1.0 - nv, 2.5);
        // near the outline (the prototype's square: max(|x|, |y|) 0.80 .. 0.96)
        float dw = sd2(vec2(p.x, -p.y) * u_k) / u_k;
        float edge_xy = smooth01(-0.20, -0.04, dw);
        vec3 c = face * (wf + wb) + cyan * ws + cyan * (rim * 0.7 + edge_xy * 0.45);
        float a = clamp(0.93 + 0.07 * lum + ws * 0.3 + rim * 0.2, 0.0, 1.0);
        frag = vec4(lin2srgb(1.0 - exp(-c * 1.25)) * a, a);
        return;
    }

    if (u_look == 1) {
        // -- the print: icon colours as they are, a soft even light, a faint gloss
        float pa = wf * tf.a + wb * tb.a;
        vec3 prem = wf * tf.rgb + wb * tb.rgb * 0.85;           // the back is seen through the plate
        vec3 ink = prem / max(pa, 1e-4);
        float lit_p = 0.90 + 0.10 * diff + 0.05 * diff2;
        bool prism = u_tint.r > 0.0;
        if (prism) ink *= lit_p;
        else ink = ink * lit_p + F * 0.25 * E + spec * 0.15 + band * 0.025;
        vec3 ink_s = lin2srgb(ink);
        // -- the glass: reflections, highlight, coloured edge glow, the band
        float Fg = 0.04 + 0.96 * pow(1.0 - nv, 5.0);
        // flat glass seen face-on is nearly invisible; the rounded rim shines
        vec3 glass = E * Fg * (0.25 + 1.05 * ws) + spec * 2.6
                   + edge * (0.008 + ws * (0.55 + 0.65 * diff))
                   + vec3(0.60, 0.75, 0.95) * 0.30 * ws * (0.35 + diff)
                   + band * (0.45 + 0.55 * ws);
        if (prism) {
            // Vary the reflection with the view, only on the bevel.
            float facet = 0.5 + 0.5 * sin(7.0 * r_w.x + 4.0 * r_w.y);
            vec3 opal = mix(u_tint, vec3(0.80, 0.64, 1.0), facet);
            glass += ws * u_sweep_gain * (0.72 * opal * opal - 0.32 * glass);
        }
        vec3 glass_s = min(lin2srgb(tonemap(glass)), vec3(GLASS_MAX));
        // low alpha: the glass adds light and barely hides what is behind it
        float ga = clamp(0.03 + 0.10 * ws + 0.55 * Fg, 0.0, GLASS_MAX);
        ga = max(ga, max(glass_s.r, max(glass_s.g, glass_s.b)));
        // print over glass (premultiplied, sRGB)
        frag = vec4(ink_s * pa + glass_s * (1.0 - pa), pa + ga * (1.0 - pa));
        return;
    }

    float lit = 0.30 + 0.95 * diff + 0.25 * diff2;
    vec3 front = tf.rgb * lit + tf.rgb * 0.12 + F * 0.9 * E + spec * 2.0;
    vec3 back = tb.rgb * 0.75 * lit + F * 0.9 * E + spec * 2.0;
    vec3 metal = edge * 0.55 + 0.45 * vec3(0.9, 0.92, 1.0);
    vec3 side = metal * E * (0.35 + 0.65 * F) * 1.1 + edge * (0.10 + 0.35 * diff) + spec * 3.0;
    vec3 c = front * wf + back * wb + side * ws;

    c += band * (wf + wb);
    frag = vec4(lin2srgb(tonemap(c)), 1.0);                   // opaque hit: premultiplied == straight
}
