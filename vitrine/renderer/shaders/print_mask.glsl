// The acrylic object's printed icon as a mask (S4 round 2): layer alpha above
// u_print_alpha is the print, below it is glass. Light passes use it to keep
// bloom and front sparkles off the icon so it stays readable.
uniform int   u_mask_on;
uniform sampler2D u_obj;      // object layer (GL orientation)
uniform vec3  u_obj_rect;     // its bottom-left x, y and size, window px (GL)
uniform float u_print_alpha;

// px: window position in GL pixels (origin bottom-left)
float print_mask(vec2 px) {
    if (u_mask_on == 0) return 0.0;
    vec2 luv = (px - u_obj_rect.xy) / u_obj_rect.z;
    if (any(lessThan(luv, vec2(0.0))) || any(greaterThan(luv, vec2(1.0)))) return 0.0;
    return smoothstep(u_print_alpha, 1.0, texture(u_obj, luv).a);
}
