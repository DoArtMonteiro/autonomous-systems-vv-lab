shader_type spatial;
// Esteira dos barcos. O ruído está preso ao mundo, para a espuma ficar para trás e não ser rebocada.
// COLOR.a é a densidade da espuma; UV.x vai de -1 a 1 na largura de cada faixa.
render_mode blend_mix, depth_draw_never, cull_disabled, shadows_disabled;

varying vec2 place;

float hash(vec2 p) {
	return fract(sin(dot(mod(p, 289.0), vec2(127.1, 311.7))) * 43758.5453);
}

float noise(vec2 p) {
	vec2 i = floor(p);
	vec2 f = fract(p);
	f = f * f * (3.0 - 2.0 * f);
	return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), f.x), mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), f.x), f.y);
}

void vertex() {
	place = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xz;
}

void fragment() {
	float grain = noise(place * 1.3) * 0.55 + noise(place * 3.7 + 17.0) * 0.30 + noise(place * 9.0 + 5.0) * 0.15;
	float clump = 0.2 + 1.7 * smoothstep(0.2, 0.8, noise(place * 0.55 + 31.0));
	float density = min(1.0, COLOR.a * clump) * (1.0 - smoothstep(0.35, 1.0, abs(UV.x) + (noise(place * 0.9) - 0.5) * 0.5));
	float foam = smoothstep(0.92 - density * 0.75, 1.10 - density * 0.55, grain);
	ALPHA = clamp(foam * 0.85 + density * density * 0.2, 0.0, 0.92) * smoothstep(0.0, 0.12, density);
	ALBEDO = vec3(0.80, 0.85, 0.87);
	ROUGHNESS = 0.9;
	SPECULAR = 0.15;
	NORMAL = normalize((VIEW_MATRIX * vec4(0.0, 1.0, 0.0, 0.0)).xyz);
}
