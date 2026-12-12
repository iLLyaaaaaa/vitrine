// Shared helpers, ported from docs/prototype/proto_v2.py.
// Never pow() a value that can be negative: GLSL leaves that undefined (NaN on
// most drivers). Use sq() for squares.
float sq(float x) { return x * x; }

// The prototype's smooth(a, b, x): works for a > b too (GLSL smoothstep does not).
float smooth01(float a, float b, float x) {
    float t = clamp((x - a) / (b - a), 0.0, 1.0);
    return t * t * (3.0 - 2.0 * t);
}

vec3 srgb2lin(vec3 c) {
    return mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(vec3(0.04045), c));
}

vec3 lin2srgb(vec3 c) {
    c = clamp(c, 0.0, 1.0);
    return mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), c));
}

// Filmic-ish tone map of the prototype.
vec3 tonemap(vec3 c) { return 1.0 - exp(-c * 1.9); }

// Wrap an angle to (-pi, pi] (numpy: np.angle(np.exp(1j * a))).
float wrap_pi(float a) { return atan(sin(a), cos(a)); }

// Studio environment: top soft box, vertical light strips, cyan floor bounce.
vec3 env(vec3 d) {
    float x = d.x, y = d.y, z = d.z;
    vec3 c = vec3(0.015, 0.02, 0.05) + vec3(0.09, 0.11, 0.20) * smooth01(-0.3, 1.0, y);
    c += vec3(2.6, 2.6, 2.7) * smooth01(0.72, 0.9, y);
    float az = atan(x, z);
    float band = smooth01(-0.35, 0.0, y) * smooth01(0.85, 0.5, y);
    c += vec3(3.2, 3.4, 3.8) * exp(-sq(wrap_pi(az + 1.05) / 0.09)) * band;
    c += vec3(3.8, 3.0, 2.2) * exp(-sq(wrap_pi(az - 1.15) / 0.07)) * band;
    c += vec3(0.6, 2.2, 3.2) * exp(-sq(wrap_pi(az - 2.6) / 0.10)) * band;
    c += vec3(2.4, 1.2, 3.2) * exp(-sq(wrap_pi(az + 2.4) / 0.06)) * band;
    c += vec3(1.4, 1.4, 1.5) * exp(-sq(wrap_pi(az - 0.35) / 0.035)) * band;
    c += vec3(0.08, 0.45, 0.65) * smooth01(-0.15, -0.6, y);
    return c;
}

float hash12(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}
