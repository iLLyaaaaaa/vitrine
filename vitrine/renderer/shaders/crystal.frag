#version 330 core
#include "fx_common.glsl"

uniform vec2 u_center;
uniform float u_time;
uniform float u_open;
uniform float u_backdrop;
out vec4 frag;

const vec3 ice = vec3(0.31,0.87,1.0);
const vec3 iris = vec3(0.68,0.32,1.0);
const vec3 gold = vec3(1.0,0.65,0.27);

vec4 over(vec4 front, vec4 back) {
    return front + back*(1.0-front.a);
}

// Refract a virtual strip of aurora through both surfaces of a unit sphere.
// The second intersection is one chord away along the internal ray.
float aurora(vec3 n, float index, float t) {
    vec3 ray = refract(vec3(0,0,-1),n,1.0/index);
    vec3 exitPoint = n - 2.0*dot(n,ray)*ray;
    vec3 outgoing = refract(ray,-exitPoint,index);
    float y = outgoing.y + 0.21*sin(4.0*outgoing.x+t) + 0.12*cos(7.0*outgoing.x-t);
    return exp(-sq((y+0.29)/0.17)) + 0.60*exp(-sq((y+0.52)/0.055));
}

vec3 floaters(vec2 p, float t) {
    vec2 cell = (p+vec2(0,16.0*t))/23.0;
    vec2 id = floor(cell);
    float seed = hash12(id);
    vec2 delta = (fract(cell)-0.5)*23.0 - vec2(4.0*sin(t+seed*32.0),8.0*(seed-0.5));
    float r = length(delta);
    float radius = 1.2+2.6*seed;
    float glint = exp(-sq(length(delta+radius*vec2(0.42,0.48))/0.92));
    float bubble = 0.38*exp(-sq((r-radius)/0.72)) + glint;
    return mix(ice,vec3(1.0),seed) * (0.68+0.30*sin(1.8*t+seed*44.0))
         * (seed > 0.74 ? bubble : 0.5*exp(-r*r));
}

// Turned brass foot with polished lips and a fluted, dark enamel centre.
vec4 pedestal(vec2 p, float t) {
    float x = abs(p.x);
    float curve = max(0.0,1.0-sq(x/83.0));
    float y = p.y-84.0-10.0*curve;
    float radius = 73.0-14.0*smoothstep(1.0,10.0,y)+20.0*smoothstep(14.0,25.0,y);
    float d = max(x-radius,max(-y,y-27.0));
    float mask = 1.0-smoothstep(-0.8,0.8,d*u_f);
    float stripe = 0.5+0.5*cos(0.14*p.x + 0.6*sin(t));
    float goldLight = 0.32+0.42*stripe+0.58*pow(stripe,8.0);
    float bevel = exp(-sq((y-1.8)/1.1)) + exp(-sq((y-22.0)/1.2));
    float flute = sq(cos(0.36*p.x));
    vec3 enamel = vec3(0.065,0.055,0.16)+iris*0.16*flute+ice*0.15*stripe;
    vec3 brass = gold*goldLight + vec3(0.67,0.54,0.42)*bevel;
    float inset = smoothstep(4.2,6.1,y)*(1.0-smoothstep(16.0,19.0,y));
    vec3 c = mix(brass,enamel,inset);
    float crest = x+abs(y-12.0);
    c = mix(c, gold, 1.0-smoothstep(7.2,8.3,crest));
    c = mix(c, ice*(0.78-0.28*sign(p.x))+vec3(0.31),1.0-smoothstep(4.4,5.6,crest));
    return vec4(min(c,vec3(1.0)),1.0)*mask;
}

void main() {
    vec2 P = pix();
    float gain = u_open*u_fx*edge_fade(P);
    if (gain <= 0.0) { frag = vec4(0); return; }
    float t = u_time;
    // A rocking square plaque can reach radius 103, including its acrylic trim.
    // Leave a clear band before the outer highlight without shrinking the label.
    float scale = (117.0/107.0)*(0.47+0.53*u_open);
    vec2 p = (P-u_center)/(u_f*scale);
    vec2 uv = p/107.0;
    float r = length(uv);
    float a = atan(uv.y,uv.x);
    float aa = 0.84/(107.0*u_f*scale);
    float mask = 1.0-smoothstep(1.0-aa,1.0+aa,r);
    vec3 n = normalize(vec3(uv.x,-uv.y,sqrt(max(0.0,1.0-r*r))));
    vec3 refl = reflect(vec3(0,0,-1),n);
    float fresnel = 0.035+0.965*pow(1.0-n.z,3.0);
    float drift = 0.16*sin(0.91*t);
    float rim = exp(-sq((r-0.977)/0.016));
    vec3 rainbow = 0.58+0.42*cos(3.0*a+0.8*t+13.0*n.z+vec3(0,2.094,4.189));
    vec3 colour = mix(iris,ice,0.5+0.5*cos(a+0.71*t));
    vec3 glow = colour*0.25*exp(-sq((r-1.0)/0.13));
    float shade = 0.28*u_backdrop*exp(-sq(r/1.1));
    vec4 result = vec4(glow,max(maxc(glow),shade));
    if (mask > 0.0) {
        vec3 light = sqrt(max(env(refl),vec3(0.0)))*fresnel*0.72;
        vec3 ribbon = vec3(aurora(n,1.43,t),aurora(n,1.46,t),aurora(n,1.49,t));
        light += ribbon*mix(ice,iris,0.45)*0.56;
        light += colour*(0.11+0.26*sq(r))+rainbow*(0.94*rim+0.40*fresnel);
        // Curved softbox reflection and a narrow reflected window.
        float arc = exp(-sq(wrap_pi(a+2.18-drift)/0.39));
        light += vec3(0.94,0.98,1.0)*arc*(exp(-sq((r-0.84)/0.069))
                             +0.65*exp(-sq((r-0.929)/0.014)));
        light += ice*exp(-sq(wrap_pi(a-0.56-drift)/0.52))*exp(-sq((r-0.87)/0.024));
        light += floaters(p,t)*smoothstep(0.42,0.78,r);
        light += gold*0.78*exp(-sq((p.y-85.0)/9.0));
        light = min(light,vec3(1.0));
        float opacity = 0.19+0.45*sq(r)+0.36*fresnel;
        result = over(vec4(light,max(maxc(light),opacity))*mask,result);
    }
    float shadow = exp(-sq(p.x/87.0)-sq((p.y-120.0)/8.0));
    result = over(vec4(0,0,0,0.52*shadow),result);
    result = over(pedestal(p,t),result);
    float spot = -2.53+drift;
    vec2 offset = p-104.0*vec2(cos(spot),sin(spot));
    result.rgb += vec3(0.86,0.96,1.0)*star_shape(offset,9.0)*(0.56+0.23*cos(2.7*t));
    result.rgb = clamp(result.rgb,0.0,1.0);
    frag = vec4(result.rgb,clamp(max(result.a,maxc(result.rgb)),0.0,1.0))*gain;
}
