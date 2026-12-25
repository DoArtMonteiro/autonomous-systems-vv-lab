shader_type sky;
// Céu ilustrativo com poeira em suspensão: horizonte claro, halo do sol e véus altos ténues.

uniform vec3 zenith : source_color = vec3(0.30, 0.26, 0.26);
uniform vec3 horizon : source_color = vec3(0.80, 0.62, 0.48);
uniform vec3 sun_haze : source_color = vec3(1.0, 0.86, 0.68);
uniform float veil = 0.35;

float grain(vec2 p) {
	vec2 q = fract(p * vec2(0.1031, 0.11369));
	q += dot(q, q.yx + 19.19);
	return fract(q.x * q.y);
}

float cloud(vec2 p) {
	vec2 i = floor(p);
	vec2 t = smoothstep(vec2(0.0), vec2(1.0), fract(p));
	return mix(mix(grain(i), grain(i + vec2(1.0, 0.0)), t.x),
		mix(grain(i + vec2(0.0, 1.0)), grain(i + vec2(1.0)), t.x), t.y);
}

float layers(vec2 p) {
	float total = 0.0;
	float weight = 0.5;
	for (int i = 0; i < 5; i++) {
		total += weight * cloud(p);
		p = mat2(vec2(1.6, 1.1), vec2(-1.1, 1.6)) * p + 7.3;
		weight *= 0.5;
	}
	return total;
}

void sky() {
	float up = max(EYEDIR.y, 0.0);
	float toward = max(dot(EYEDIR, LIGHT0_DIRECTION), 0.0);
	vec3 color = mix(horizon, zenith, pow(1.0 - exp(-up * 3.4), 0.85));
	color += sun_haze * (0.13 * pow(toward, 5.0) + 0.22 * pow(toward, 40.0));
	vec2 plane = EYEDIR.xz / (up + 0.16);
	float wisps = layers(plane * vec2(0.9, 2.3) + layers(plane * 0.8) * 1.4);
	float cover = smoothstep(0.50, 0.80, wisps) * smoothstep(0.03, 0.22, up);
	color = mix(color, horizon * 1.12 + sun_haze * 0.12 * toward, cover * veil);
	if (!AT_CUBEMAP_PASS) {
		color += sun_haze * 9.0 * smoothstep(0.99992, 0.99996, toward);
	}
	COLOR = color;
}
