#version 330 core
#include "fx_common.glsl"

uniform int u_variant;
uniform vec2 u_center;
uniform float u_time;
uniform float u_open;
uniform float u_backdrop;
out vec4 frag;

const float TAU = 6.2831853;
vec3 gold;
vec3 violet;
const vec3 pearl = vec3(1.0, 0.91, 0.58);


// Screen-space filtering keeps the foreshortened floor markings legible.
float ink(float d, float width) {
    float aa = max(0.65/u_f, 0.55*fwidth(d));
    return (1.0 - smoothstep(max(0.0,width-aa),width+aa,abs(d))) * min(1.0,width/aa);
}

vec2 sector(float r, float angle, float count) {
    float stepAngle = TAU/count;
    float a = mod(angle + 0.5*stepAngle, stepAngle) - 0.5*stepAngle;
    return r * vec2(cos(a), sin(a));
}

// A circular inscription of 32 angular sigils, built from local strokes.
float inscription(float r, float a) {
    vec2 q = sector(r, a, 32.0) - vec2(105.0, 0.0);
    float id = mod(floor(a*32.0/TAU + 0.5), 4.0);
    float spine = max(abs(q.x)-5.6, abs(q.y));
    float fork = max(abs(q.x - 3.0 + abs(q.y)), abs(q.y)-4.5);
    float diamond = abs(q.x) + abs(q.y) - 5.4;
    float slash = max(abs(q.x + q.y*0.62), abs(q.y)-4.8);
    float d = id < 0.5 ? min(spine, fork) :
              id < 1.5 ? abs(diamond) :
              id < 2.5 ? min(spine, slash) : min(fork, abs(q.x + 2.0 + abs(q.y)));
    return ink(d, 0.96) * (1.0-smoothstep(6.0,7.5,abs(q.x)));
}

vec3 embers(vec2 p, float t) {
    // Each cell travels upward as a whole, so crossing a row never pops a mote.
    vec2 grid = (p + vec2(0.0, 38.0*t))/26.0;
    vec2 id = floor(grid);
    float h = hash12(id);
    vec2 d = (fract(grid)-0.5)*26.0;
    d -= vec2(5.0*sin(6.28*h+1.4*t), 12.0*(h-0.5));
    float twinkle = sq(0.5+0.5*sin(3.0*t+43.0*h));
    float mote = exp(-sq(abs(d.x)+0.57*abs(d.y))) + 0.19*exp(-dot(d,d)/10.0);
    return mix(gold,pearl,h) * mote * twinkle * smoothstep(0.24,0.7,h);
}

void main() {
    gold = u_variant == 1 ? vec3(0.32,1.0,0.90) :
           u_variant == 2 ? vec3(1.0,0.80,0.38) : vec3(1.0,0.61,0.17);
    violet = u_variant == 1 ? vec3(0.18,0.46,1.0) :
             u_variant == 2 ? vec3(1.0,0.16,0.39) : vec3(0.53,0.19,1.0);
    vec2 pixel = pix();
    vec2 p = (pixel-u_center)/u_f;
    float t = u_time;
    float gain = u_open*u_fx*edge_fade(pixel);
    float reveal = smoothstep(0.12,0.73,t);
    float seal = smoothstep(0.34,0.93,t);
    float expand = (0.67+0.33*u_open)*(0.84+0.16*reveal);
    vec2 q = (p+vec2(0,15))/expand;
    float r = length(q);
    float a = atan(q.y,q.x);
    float theta = a + 0.19*t + 0.36*(1.0-reveal);
    float spin = a - 0.34*t;
    float pulse = 0.5+0.5*cos(8.0*theta-2.5*t);

    // A gold inscription between two counter-rotating squares and a violet halo.
    float halo = exp(-sq((r-103.0)/24.0));
    float rings = ink(r-96.0,1.2) + ink(r-114.0,1.3) + 0.53*ink(r-118.0,0.8);
    float script = inscription(r,spin);
    vec2 oct = sector(r,theta,8.0);
    vec2 corner = sector(r,theta+TAU/16.0,8.0);
    float filigree = ink(oct.x-84.0,1.0) + ink(corner.x-88.0,0.9);
    float petals = ink(length(oct-vec2(79.0,0.0))-46.0,0.86);
    float lattice = ink(sector(r,theta,4.0).x-89.0,1.15)
                  + ink(sector(r,theta+TAU/8.0,4.0).x-89.0,1.15);
    vec3 light = violet * (0.21*halo + 0.18*exp(-sq(r/90.0)));
    light += reveal * (gold * (0.83*rings + 0.62*filigree + 0.28*petals)
                     + mix(violet,pearl,0.34)*0.78*lattice);
    light += seal * pearl * script * (0.68+0.32*pulse);

    // Eight orbiting jewel settings with faceted cores and staggered glints.
    vec2 j = oct - vec2(128.0,0.0);
    float cut = abs(j.x)*0.70+abs(j.y);
    float bezel = ink(cut-9.4,1.25) + 0.58*ink(cut-12.8,0.85);
    float gem = 1.0-smoothstep(6.2,7.8,cut);
    float facet = 0.5+0.25*clamp(j.x,-1.0,1.0)+0.17*clamp(j.y,-1.0,1.0);
    vec3 stone = mix(0.85*violet, mix(violet,vec3(1.0),0.73),facet);
    float shine = pow(0.5+0.5*cos(a-1.6*t),12.0);
    light += seal*(gold*bezel + stone*gem + violet*0.37*exp(-dot(j,j)/160.0)
                   + pearl*star_shape(j,6.0)*shine*0.72);

    // Dissolve the lower arc behind the pool instead of stacking two sets
    // of fine lines under the icon.
    float arch = 1.0-smoothstep(41.0,81.0,p.y);
    light *= arch;

    // Horizontal summoning pool with a moving rim and rising light curtains.
    vec2 floorP = (p-vec2(0.0,91.0))/vec2(1.0,0.245);
    float radius = length(floorP)/(0.48+0.52*u_open);
    float angle = atan(floorP.y,floorP.x);
    float rim = ink(radius-117.0,2.0) + 0.68*ink(radius-107.0,1.7);
    float arc = pow(sq(cos(3.0*angle-2.2*t)),3.0);
    float star = ink(sector(radius,angle+0.44*t,3.0).x-49.0,1.6)
               + ink(sector(radius,angle+0.44*t+TAU/6.0,3.0).x-49.0,1.6);
    float pool = exp(-sq((radius-104.0)/19.0));
    light += pearl*rim*(0.58+arc) + violet*(0.62*pool+0.26*exp(-sq(radius/89.0)))
           + gold*star*0.82;
    float beam = pow(sq(cos(0.116*p.x+sin(0.051*p.x+t))),5.0);
    float curtain = exp(-sq((abs(p.x)-79.0)/25.0))*smoothstep(-83.0,86.0,p.y)
                  * (1.0-smoothstep(83.0,96.0,p.y));
    light += mix(violet,gold,beam)*curtain*(0.36+beam*0.46);
    light += embers(p,t)*(1.0-smoothstep(105.0,157.0,length(p)));

    float shade = max(0.71*halo*arch,0.54*exp(-sq(radius/120.0)));
    vec4 glow = glow_layer(light);
    frag = vec4(glow.rgb,max(glow.a,shade*(0.48+0.52*u_backdrop)))*gain;
}
