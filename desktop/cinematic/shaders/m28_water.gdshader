shader_type spatial;
// Mar da base costeira. Opaco: a cor vem da profundidade do fundo, sem cópia do ecrã. Só imagem.
render_mode diffuse_burley, cull_back;

uniform highp sampler2D seabed : filter_linear_mipmap, repeat_disable;
uniform sampler2D noise_map : filter_linear_mipmap, repeat_enable;
uniform float SPAN = 768.0;
uniform vec3 shallow : source_color = vec3(0.20, 0.42, 0.40);
uniform vec3 deep : source_color = vec3(0.015, 0.095, 0.16);

varying vec3 place;

float floor_depth(vec2 p) {
	vec2 uv = vec2(p.x + SPAN, SPAN - p.y) / (2.0 * SPAN);
	if (any(greaterThan(abs(uv - 0.5), vec2(0.499)))) {
		return 20.0;
	}
	return -textureLod(seabed, uv, 0.0).r;
}

void vertex() {
	place = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	float near = 1.0 - smoothstep(120.0, 420.0, length(place - CAMERA_POSITION_WORLD));
	float depth = clamp(floor_depth(place.xz) * 0.6, 0.0, 1.0);
	// Três ondas simples; a amplitude desaparece na linha de água.
	float swell = sin(place.z * 0.21 + place.x * 0.05 - TIME * 1.3) * 0.11
		+ sin(place.z * 0.37 - place.x * 0.19 - TIME * 1.9) * 0.05
		+ sin(place.x * 0.51 + place.z * 0.44 - TIME * 2.6) * 0.022;
	VERTEX.y += swell * near * depth;
}

void fragment() {
	vec2 p = place.xz;
	float depth = floor_depth(p);
	float range = length(place - CAMERA_POSITION_WORLD);
	float calm = 1.0 - smoothstep(60.0, 900.0, range) * 0.72;
	vec2 wind = vec2(0.03, -0.11) * TIME;
	vec2 a = texture(noise_map, (p + wind * 22.0) * 0.011).rg - 0.5;
	vec2 b = texture(noise_map, (p - wind.yx * 9.0) * 0.047).ba - 0.5;
	vec2 tilt = (a * 0.85 + b * 0.55) * calm;
	float swell = cos(p.y * 0.21 + p.x * 0.05 - TIME * 1.3);
	vec3 normal = normalize(vec3(tilt.x * 0.55, 1.0, tilt.y * 0.55 - swell * 0.05 * calm));
	NORMAL = normalize((VIEW_MATRIX * vec4(normal, 0.0)).xyz);
	vec3 color = mix(shallow, deep, smoothstep(0.2, 6.0, depth));
	// Espuma na rebentação, em faixas que avançam para a praia.
	float froth = texture(noise_map, p * 0.19 + wind).g;
	float bands = sin(depth * 11.0 + TIME * 1.4 + froth * 5.0);
	float foam = smoothstep(0.55, 0.0, depth) * smoothstep(0.35, 0.95, bands * 0.5 + froth)
		+ smoothstep(0.14, 0.0, depth + 0.06 * (froth - 0.5));
	foam = clamp(foam, 0.0, 1.0);
	ALBEDO = mix(color, vec3(0.82, 0.85, 0.86), foam);
	ROUGHNESS = mix(0.07 + 0.16 * smoothstep(200.0, 1500.0, range), 0.7, foam);
	SPECULAR = 0.5;
}
