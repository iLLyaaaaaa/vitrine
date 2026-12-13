#version 330 core
#include "fx_common.glsl"

uniform vec2 u_center;
uniform float u_time;
uniform float u_open;
uniform float u_backdrop;
out vec4 frag;

// A circular orbit projected onto the desktop. The near half grows and brightens.
vec3 orbit(vec2 point, vec2 axes, float angle, float phase, float radius, vec3 hue) {
    float c = cos(angle), s = sin(angle);
    vec2 p = mat2(c, -s, s, c) * point;
    vec2 unit = p / axes;
    float r = length(unit);
    float distancePx = (r - 1.0) / max(length(unit / axes) / max(r, 0.001), 0.001);
    float width = max(0.78, 0.74 / u_f);
    float thread = exp(-sq(distancePx / width));
    float haze = exp(-sq(distancePx / 5.0));
    float depth = 0.58 + 0.36 * clamp(unit.y, -1.0, 1.0);
    vec2 direction = vec2(cos(phase), sin(phase));
    float behind = dot(unit, vec2(direction.y, -direction.x));
    float tail = smoothstep(-0.03, 0.08, behind)
               * exp(-5.0 * max(0.0, 1.0 - dot(unit, direction)));
    vec3 path = hue * depth * (thread * (0.40 + 0.8 * tail) + haze * (0.08 + 0.32 * tail));

    vec2 delta = p - axes * direction;
    float size = radius * (1.0 + 0.19 * direction.y);
    vec2 uv = delta / size;
    float d = length(uv);
    float aa = 0.65 / (size * u_f);
    float body = 1.0 - smoothstep(1.0 - aa, 1.0 + aa, d);
    vec3 n = vec3(uv, sqrt(max(0.0, 1.0 - d*d)));
    float sun = max(0.0, dot(n, normalize(vec3(-0.6, -0.7, 0.52))));
    vec3 moon = hue * (0.21 + 0.76 * sun) + vec3(0.56) * pow(sun, 5.0)
              + hue * 0.45 * pow(1.0 - n.z, 2.0);
    return mix(path + hue * 0.42 * exp(-sq(d / 1.8)), moon, body);
}

float dust(vec2 p) {
    vec2 cell = floor(p / 20.0);
    vec2 seed = fract(sin(vec2(dot(cell, vec2(17.7, 81.3)), dot(cell, vec2(61.2, 43.7)))) * 947.3);
    vec2 d = mod(p, 20.0) - (3.0 + 14.0 * seed);
    float pulse = 0.55 + 0.32 * sin(1.6 * u_time + 31.0 * seed.x);
    return pulse * smoothstep(0.52, 0.95, seed.y) * exp(-dot(d,d) / 1.4);
}

void main() {
    vec2 pixel = pix();
    vec2 p = (pixel - u_center) / u_f;
    float gain = u_open * u_fx * edge_fade(pixel);
    if (gain <= 0.0) {
        frag = vec4(0.0);
        return;
    }
    float t = u_time;
    float scale = 0.52 + 0.48 * u_open;
    vec3 ice = vec3(0.35, 0.80, 1.0);
    vec3 gold = vec3(1.0, 0.68, 0.31);
    vec3 light = orbit(p, scale * vec2(134, 78), -0.46, 1.06*t + 2.6, 7.2, ice)
               + orbit(p, scale * vec2(112, 72), 0.65, 1.39*t - 0.9, 4.6, gold);
    float cloud = exp(-dot(p,p) / 11900.0);
    vec3 nebula = mix(ice, vec3(0.67, 0.37, 1.0), 0.5 + 0.5*sin(0.024*p.x + 0.36*t));
    light += nebula * cloud * (0.13 + 0.20 * exp(-sq((p.y + 0.42*p.x) / 31.0)));
    light += vec3(0.85, 0.91, 1.0) * dust(p) * (1.0 - smoothstep(105.0, 165.0, length(p)));
    vec4 glow = glow_layer(light);
    frag = vec4(glow.rgb, max(glow.a, 0.49 * cloud * u_backdrop)) * gain;
}
