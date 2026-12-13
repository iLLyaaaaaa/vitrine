#version 330 core
#include "fx_common.glsl"

uniform int u_variant;
uniform vec2 u_center;
uniform float u_time;
uniform float u_open;
uniform float u_backdrop;
out vec4 frag;

// Layered, slowly curling spiral arms. Interpolate lattice values to keep
// the filaments continuous as the sky drifts, even at 30 fps.
float noise2d(vec2 p) {
    vec2 i = floor(p), w = fract(p);
    w = w*w*(3.0 - 2.0*w);
    return mix(mix(hash12(i), hash12(i+vec2(1,0)), w.x),
               mix(hash12(i+vec2(0,1)), hash12(i+vec2(1)), w.x), w.y);
}

vec3 galaxy(vec2 p, float t) {
    vec2 q = vec2(0.90*p.x - 0.44*p.y, (0.44*p.x + 0.90*p.y)*1.22);
    float r = length(q);
    float twist = 0.017*r - 0.14*t;
    vec2 v = mat2(cos(twist), sin(twist), -sin(twist), cos(twist))*q;
    float clouds = 0.58*noise2d(v/39.0) + 0.29*noise2d(v/15.0) + 0.13*noise2d(v/5.5);
    float lane = v.y + (clouds - 0.5)*49.0;
    float arms = exp(-sq(lane/38.0)) + 0.6*exp(-sq((lane-18.0)/9.0));
    vec3 violet = vec3(0.57, 0.25, 1.0);
    vec3 tint = mix(violet, vec3(0.10,0.72,1.0), smoothstep(-48.0,48.0,v.x));
    tint = mix(tint, vec3(1.0,0.30,0.64), smoothstep(0.57,0.85,clouds)*0.76);
    return tint * (0.15 + arms) * (0.12 + 1.25*sq(clouds))
           * (1.0 - smoothstep(65.0,171.0,r));
}

// A circular orbit projected onto the desktop. The near half grows and brightens.
vec3 orbit(vec2 point, vec2 axes, float angle, float phase, float radius, vec3 hue, inout float transmittance) {
    float c = cos(angle), s = sin(angle);
    vec2 p = mat2(c, -s, s, c) * point;
    vec2 unit = p / axes;
    float r = length(unit);
    float distancePx = (r - 1.0) / max(length(unit / axes) / max(r, 0.001), 0.001);
    float width = max(1.06, 0.83 / u_f);
    float thread = exp(-sq(distancePx / width));
    float haze = exp(-sq(distancePx / 5.0));
    float depth = 0.71 + 0.29 * clamp(unit.y, -1.0, 1.0);
    vec2 direction = vec2(cos(phase), sin(phase));
    float behind = dot(unit, vec2(direction.y, -direction.x));
    float tail = smoothstep(-0.03, 0.08, behind)
               * exp(-2.5 * max(0.0, 1.0 - dot(unit / max(r,0.001), direction)));
    // Sibling strands and a stream of golden / icy beads follow the planet.
    float bead = pow(max(0.0, cos(36.0 * (atan(unit.y,unit.x) - 0.18*phase))), 4.0);
    float lace = exp(-sq((distancePx-5.5)/width)) * (0.16 + 0.68*bead)
               + exp(-sq((distancePx+4.0)/width)) * (0.09 + 0.42*tail);
    vec3 path = hue * depth * (thread * (0.52 + tail) + haze * (0.12 + 0.46 * tail) + lace);
    path += vec3(0.52) * thread * tail;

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
    // Reserve a little dark sky around each silhouette, even when a bright
    // spiral arm or the other trail is directly behind it.
    transmittance *= smoothstep(1.03, 2.85, d);
    float halo = exp(-sq(d / 1.85));
    vec3 space = path * smoothstep(1.0, 1.75, d) + hue * 0.30 * halo;
    if (radius > 10.0 && u_variant == 1) {
        // Ocean, slowly turning continents and a little polar ice.
        if (d < 1.0+aa) {
            vec2 terrain = uv*3.5 + vec2(u_time*0.52, 0.0);
            float land = noise2d(terrain)+0.32*noise2d(terrain*2.3);
            vec3 surface = mix(vec3(0.08,0.35,0.98),vec3(0.18,0.95,0.52),
                               smoothstep(0.62,0.74,land));
            surface = mix(surface,vec3(0.95),smoothstep(0.65,0.90,abs(uv.y)));
            moon = surface*(0.27+0.75*sun)+hue*pow(1.0-n.z,2.0);
        }
    } else if (radius > 10.0 && u_variant == 2) {
        // A dark crust split by luminous moving fissures.
        if (d < 1.0+aa) {
            float lava = noise2d(uv*3.0+vec2(0.4*u_time,0.0));
            float cracks = exp(-sq((lava-0.52)/0.083));
            moon = vec3(0.26,0.06,0.12)*(0.7+sun)+vec3(1.0,0.52,0.04)*cracks
                 + vec3(1.0,0.32,0.05)*sq(1.0-n.z);
        }
    } else if (radius > 10.0 && u_variant == 3) {
        // Occulted star: dark disc, irregular corona and a diamond of light.
        float a = atan(uv.y,uv.x);
        moon = vec3(0.03,0.02,0.09) + hue*0.34*sq(1.0-n.z);
        space += hue*exp(-sq((d-1.0)/0.45))*(0.62+0.43*sq(cos(7.0*a-u_time)))
               + vec3(1.0,0.85,0.64)*star_shape(delta-size*vec2(0.8,-0.6),5.5);
    } else if (radius > 10.0) {
        // A banded gas giant. Its equatorial ring passes behind the upper
        // hemisphere, then in front of the lower one.
        float latitude = uv.y + 0.13*n.z + 0.04*sin(5.0*uv.x + u_time);
        moon *= 0.91 + 0.12*sin(15.0*latitude) + 0.06*cos(26.0*latitude);
        float ring = length(uv * vec2(1.0, 3.3));
        float belt = 0.77 * exp(-sq((ring-1.63)/0.25))
                   + 0.46 * exp(-sq((ring-2.04)/0.09));
        vec3 silver = mix(hue, vec3(1.0), 0.58);
        space = mix(space, silver, belt);
        if (uv.y >= 0.0) moon = mix(moon, silver, belt);
    } else {
        // Short diffraction spikes around the smaller sun.
        if (u_variant == 1) {
            moon *= 0.75+0.25*noise2d(uv*5.0);
        } else if (u_variant == 2) {
            vec2 tangent = normalize(axes * vec2(-direction.y,direction.x));
            float streak = abs(dot(delta,vec2(-tangent.y,tangent.x)));
            float trail = exp(-sq(streak/2.8)-sq((dot(delta,tangent)+10.0)/13.0));
            space += hue*trail*(1.0-smoothstep(21.0,34.0,length(delta)));
        } else {
            space += hue * 0.42 * star_shape(delta, 8.0);
        }
    }
    return mix(space, moon, body);
}

float dust(vec2 p) {
    vec2 cell = floor(p / 20.0);
    vec2 seed = fract(sin(vec2(dot(cell, vec2(17.7, 81.3)), dot(cell, vec2(61.2, 43.7)))) * 947.3);
    vec2 d = mod(p, 20.0) - (3.0 + 14.0 * seed);
    float pulse = 0.55 + 0.32 * sin(1.6 * u_time + 31.0 * seed.x);
    float point = exp(-dot(d,d) / 1.65);
    if (seed.y > 0.91) point += 0.86 * star_shape(d, 2.7);
    return pulse * smoothstep(0.30, 0.85, seed.y) * point;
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
    float arrival = smoothstep(0.12, 0.85, t);
    vec3 ice = vec3(0.35, 0.80, 1.0);
    vec3 gold = vec3(1.0, 0.68, 0.31);
    if (u_variant == 1) { ice = vec3(0.14,0.94,0.72); gold = vec3(0.90,0.94,1.0); }
    if (u_variant == 2) { ice = vec3(1.0,0.32,0.13); gold = vec3(0.33,0.89,1.0); }
    if (u_variant == 3) { ice = vec3(1.0,0.49,0.85); gold = vec3(0.75,0.49,1.0); }
    float unfold = 1.0 - arrival;
    float throughIce = 1.0, throughGold = 1.0;
    float phaseA = 0.87*t + 2.6 - 0.65*unfold + 1.57*float(u_variant);
    float phaseB = 1.31*t - 0.9 - 0.48*unfold - 1.05*float(u_variant);
    vec3 planet = orbit(p, scale * vec2(137, 88), -0.46 + 0.53*unfold,
                       phaseA, u_variant == 0 ? 12.5 : 15.0, ice, throughIce);
    vec3 sun = orbit(p, scale * vec2(115, 77), 0.65 - 0.49*unfold,
                       phaseB, 7.0, gold, throughGold);
    float cloud = exp(-dot(p,p) / 11900.0);
    vec3 light = galaxy(p / scale, t);
    // A single soft outward wave as the orbital planes unfold.
    float wave = exp(-sq((length(p) - 43.0 - 116.0*arrival)/6.0));
    light += mix(ice, gold, 0.5) * wave * 0.42 * sin(3.14159265*arrival);
    light += vec3(0.85, 0.91, 1.0) * dust(p) * (1.0 - smoothstep(105.0, 165.0, length(p)));
    // Let the nearer body pass in front at a conjunction.
    light *= throughIce * throughGold;
    if (sin(phaseA) > sin(phaseB))
        light += planet + throughIce * sun;
    else
        light += sun + throughGold * planet;
    vec4 glow = glow_layer(light);
    frag = vec4(glow.rgb, max(glow.a, max(0.49 * cloud * u_backdrop, 0.83 * (1.0 - throughIce * throughGold)))) * gain;
}
