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

// A solid optical sphere in a dark studio. The virtual horizon appears
// inverted through the glass, with the brass cradle reflected below it.
vec3 crystal(vec3 n, float r, float a, float t) {
    vec3 eye = vec3(0,0,-1);
    vec3 ray = refract(eye,n,1.0/1.54);
    vec3 exitPoint = n - 2.0*dot(n,ray)*ray;
    vec3 outRay = refract(ray,-exitPoint,1.54);
    vec3 reflection = reflect(eye,n);
    float swing = 0.22*sin(1.65*t);
    float depth = 1.0-n.z;
    float horizon = outRay.y + 0.11*outRay.x + 0.05*sin(t);
    vec3 glass = mix(vec3(0.018,0.036,0.105),vec3(0.19,0.40,0.64),
                     smoothstep(-0.55,0.84,horizon));
    glass += vec3(0.14,0.27,0.37)*exp(-sq((horizon-0.42)/0.20));
    glass += vec3(0.14,0.12,0.17)*exp(-sq((horizon+0.42)/0.23));
    glass *= 1.0-0.84*smoothstep(0.81,0.96,r);

    // The broad, dark bevel separates two reflected arcs. Keep most of the
    // circumference unlit so it reads as thick glass on a pale desktop too.
    float arc = exp(-sq(wrap_pi(a-0.79-swing)/0.70));
    float focus = 0.825+0.035*cos(2.0*a+1.2*t);
    glass += mix(ice,vec3(1.0),0.47)*arc*(0.81*exp(-sq((r-focus)/0.062))
                                      +0.55*exp(-sq((r-focus-0.074)/0.013)));
    glass += gold*0.50*exp(-sq(wrap_pi(a-1.65)/0.47))*exp(-sq((r-0.76)/0.048));
    float edge = exp(-sq((r-0.972)/0.023));
    float light = sq(max(0.0,cos(3.0*a+0.68*t)));
    glass += vec3(0.59,0.77,0.98)*edge*(0.16+0.84*light);
    glass += sqrt(max(env(reflection),vec3(0.0)))*(0.035+0.59*pow(depth,4.0));

    // A curved studio window with mullions on the upper left.
    float x = wrap_pi(a+2.20-swing);
    float y = r-0.82+0.18*x*x;
    float window = (1.0-smoothstep(0.29,0.35,abs(x)))
                 * (1.0-smoothstep(0.059,0.085,abs(y)));
    float bars = smoothstep(0.009,0.024,abs(x+0.078))
               * smoothstep(0.006,0.022,abs(x-0.184));
    glass += vec3(0.85,0.95,1.0)*window*(0.26+0.74*bars);
    glass += 0.55*exp(-sq(x/0.49)-sq((y-0.104)/0.014));
    glass += vec3(0.58,0.75,0.98)*exp(-sq(wrap_pi(a-2.91-swing)/0.38)
                                        -sq((r-0.88)/0.046));
    return min(glass,vec3(1.0));
}

// Turned brass foot with polished lips and a fluted, dark enamel centre.
vec4 pedestal(vec2 p, float t) {
    float x = abs(p.x);
    float curve = max(0.0,1.0-sq(x/83.0));
    float y = p.y-78.0-14.0*curve;
    float radius = 78.0-14.0*smoothstep(1.0,10.0,y)+23.0*smoothstep(14.0,25.0,y);
    float d = max(x-radius,max(-y,y-30.0));
    float mask = 1.0-smoothstep(-0.8,0.8,d*u_f);
    float stripe = 0.5+0.5*cos(0.14*p.x + 0.6*sin(t));
    float goldLight = 0.24+0.39*stripe+0.48*pow(stripe,8.0);
    float bevel = exp(-sq((y-1.8)/1.1)) + exp(-sq((y-22.0)/1.2));
    float flute = sq(cos(0.36*p.x));
    vec3 enamel = vec3(0.065,0.055,0.16)+iris*0.16*flute+ice*0.15*stripe;
    vec3 brass = gold*goldLight + vec3(0.67,0.54,0.42)*bevel;
    float inset = smoothstep(4.2,6.1,y)*(1.0-smoothstep(16.0,19.0,y));
    vec3 c = mix(brass,enamel,inset);
    float crest = x+abs(y-12.0);
    c = mix(c, gold, 1.0-smoothstep(7.2,8.3,crest));
    c = mix(c, ice*(0.78-0.28*sign(p.x))+vec3(0.31),1.0-smoothstep(4.4,5.6,crest));
    // Curved gilt fingers clasp the lower sides of the ball.
    float h = clamp((p.y-54.0)/40.0,0.0,1.0);
    float offset = x - (95.0-30.0*h-8.0*h*h);
    float width = 1.0+9.0*h+2.2*exp(-sq((h-0.17)/0.10));
    float grip = max(abs(offset)-width,max(54.0-p.y,p.y-94.0));
    vec3 metal = gold*(0.24+0.49*smoothstep(-width,width,offset))
               + vec3(0.91,0.74,0.48)*exp(-sq((offset+0.26*width)/1.64));
    float claw = (1.0-smoothstep(-0.9,0.9,grip*u_f))*(1.0-smoothstep(82.0,92.0,p.y));
    return over(vec4(min(metal,vec3(1)),1.0)*claw,vec4(min(c,vec3(1.0)),1.0)*mask);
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
    vec4 result = vec4(0.0);
    if (mask > 0.0) {
        float opacity = mix(0.46+0.14*u_backdrop,0.99,smoothstep(0.53,0.93,r));
        vec3 light = crystal(n,r,a,t);
        result = vec4(light,max(maxc(light),opacity))*mask;
    }
    float shadow = exp(-sq(p.x/87.0)-sq((p.y-120.0)/8.0));
    result = over(vec4(0,0,0,0.52*shadow),result);
    result = over(pedestal(p,t),result);
    float spot = -2.48+0.22*sin(1.65*t);
    vec2 offset = p-98.0*vec2(cos(spot),sin(spot));
    result.rgb += vec3(0.95,0.98,1.0)*star_shape(offset,6.0)*(0.37+0.18*cos(2.7*t));
    result.rgb = clamp(result.rgb,0.0,1.0);
    frag = vec4(result.rgb,clamp(max(result.a,maxc(result.rgb)),0.0,1.0))*gain;
}
