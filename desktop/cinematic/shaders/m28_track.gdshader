shader_type spatial;
// Rasto das rodas nos mundos do M28: solo comprimido com marcas das garras. Efeito visual, sem deformação do terreno.
render_mode blend_mix, depth_draw_never, shadows_disabled, cull_disabled;

uniform vec3 dark : source_color;
uniform vec3 light : source_color;
varying float strength;

void vertex() {
	strength = COLOR.r;
	vec4 view = MODELVIEW_MATRIX * vec4(VERTEX, 1.0);
	view.xyz *= 1.0 - 0.02 / max(length(view.xyz), 0.5);
	POSITION = PROJECTION_MATRIX * view;
}

void fragment() {
	float side = abs(UV.x - 0.5) * 2.0;
	float wide = fwidth(UV.y) / 0.068;
	float bar = 0.5 + 0.5 * cos(UV.y * 6.2831 / 0.068);
	bar = mix(bar, 0.5, smoothstep(0.25, 0.8, wide));
	float berm = smoothstep(0.80, 0.90, side) * (1.0 - smoothstep(0.93, 1.0, side));
	float bed = 1.0 - smoothstep(0.80, 0.90, side);
	ALBEDO = mix(dark, light, clamp(bar * 0.42 + berm, 0.0, 1.0));
	ALPHA = strength * clamp(bed * (0.74 - 0.30 * bar) + berm * 0.35, 0.0, 1.0);
	ROUGHNESS = 0.95;
	SPECULAR = 0.12;
}
