shader_type spatial;
// Cascalho decorativo. Encolhe perto do fim do alcance, em vez de desaparecer de repente.
render_mode diffuse_burley;

uniform float fade_start = 34.0;
uniform float fade_end = 48.0;
uniform float gloss = 0.05;

void vertex() {
	float range = length((MODELVIEW_MATRIX * vec4(0.0, 0.0, 0.0, 1.0)).xyz);
	VERTEX *= 1.0 - smoothstep(fade_start, fade_end, range);
}

void fragment() {
	ALBEDO = COLOR.rgb;
	ROUGHNESS = 1.0 - gloss * 5.0;
	SPECULAR = 0.2 + gloss;
}
