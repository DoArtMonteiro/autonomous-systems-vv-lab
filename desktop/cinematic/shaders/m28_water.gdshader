shader_type spatial;
// Mar da base costeira. Opaco: a cor vem da profundidade do fundo, sem cópia do ecrã. Só imagem.
render_mode diffuse_burley, cull_back;

uniform highp sampler2D seabed : filter_linear_mipmap, repeat_disable;
uniform sampler2D noise_map : filter_linear_mipmap, repeat_enable;
uniform float SPAN = 768.0;
uniform vec3 shallow : source_color = vec3(0.20, 0.42, 0.40);
uniform vec3 deep : source_color = vec3(0.015, 0.095, 0.16);

// Mar em volta do arquipélago (m28_world.gd define SEA): alturas finas da grelha do motor, ondulação com
// relógio da cena e fundo visível nas águas baixas. Sem SEA, o sombreador da base costeira não muda.
#ifdef SEA
uniform highp sampler2D bed_map : filter_linear_mipmap, repeat_disable;
uniform float bed_half = 768.0;
uniform float bed_step = 1.5;
uniform float bed_side = 1025.0;
uniform float sea_time = 0.0;
uniform vec2 wind_way = vec2(0.87, -0.5);
// Casco aberto, no referencial do modelo: (z, meia boca, borda, quilha) por estação. Dentro dele não há água.
uniform bool hull_dry = false;
uniform mat4 hull_inverse;
uniform vec4 hull_lines[10];
// Flutuadores ou casco que tocam na água: (x, z, meia largura, meio comprimento). Largura 0 = nenhum.
uniform mat4 float_inverse;
uniform vec4 floats[2];
#endif

varying vec3 place;

float floor_depth(vec2 p) {
#ifdef SEA
	if (max(abs(p.x), abs(p.y)) < bed_half) {
		vec2 at = (vec2(p.x + bed_half, bed_half - p.y) / bed_step + 0.5) / bed_side;
		return -textureLod(bed_map, at, 0.0).r;
	}
#endif
	vec2 uv = vec2(p.x + SPAN, SPAN - p.y) / (2.0 * SPAN);
	if (any(greaterThan(abs(uv - 0.5), vec2(0.499)))) {
		return 20.0;
	}
	return -textureLod(seabed, uv, 0.0).r;
}

#ifdef SEA
// Altura e declive de três ondas; os números repetem-se em SWELL, em m28_world.gd.
vec3 swell_at(vec2 p) {
	vec3 sum = vec3(0.0);
	vec4 waves[3] = vec4[](vec4(0.058, 0.21, 1.43, 0.0), vec4(0.034, 0.37, 1.90, 0.61), vec4(0.016, 0.53, 2.28, -0.87));
	for (int i = 0; i < 3; i++) {
		float c = cos(waves[i].w);
		float s = sin(waves[i].w);
		vec2 way = vec2(wind_way.x * c - wind_way.y * s, wind_way.x * s + wind_way.y * c);
		float phase = dot(way, p) * waves[i].y - sea_time * waves[i].z;
		sum += vec3(waves[i].x * sin(phase), waves[i].x * waves[i].y * cos(phase) * way);
	}
	return sum;
}

void vertex() {
	place = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	float near = 1.0 - smoothstep(150.0, 290.0, length(place.xz - CAMERA_POSITION_WORLD.xz));
	if (near > 0.0) {
		VERTEX.y += swell_at(place.xz).x * near * clamp(floor_depth(place.xz) * 0.6, 0.0, 1.0);
	}
}

void fragment() {
	if (hull_dry) {
		vec3 inside = (hull_inverse * (INV_VIEW_MATRIX * vec4(VERTEX, 1.0))).xyz;
		for (int i = 0; i < 9; i++) {
			vec4 a = hull_lines[i];
			vec4 b = hull_lines[i + 1];
			if (inside.z >= a.x && inside.z < b.x) {
				vec4 s = mix(a, b, (inside.z - a.x) / (b.x - a.x));
				float t = clamp((s.z - inside.y) / (s.z - s.w), 0.0, 1.0);
				if (abs(inside.x) < s.y * pow(max(0.0, 1.0 - pow(t, 2.3)), 0.52) - 0.03) {
					discard;
				}
			}
		}
	}
	vec2 p = place.xz;
	float depth = floor_depth(p);
	vec3 toward = CAMERA_POSITION_WORLD - place;
	float range = length(toward);
	vec3 gaze = toward / range;
	float calm = 1.0 - smoothstep(60.0, 1400.0, range) * 0.78;
	vec2 wind = wind_way * sea_time;
	vec2 a = texture(noise_map, (p - wind * 2.6) * 0.011).rg - 0.5;
	vec2 b = texture(noise_map, (p - wind * 1.5) * 0.047 + 0.31).ba - 0.5;
	vec2 c = texture(noise_map, p * 0.19 - wind * 0.27).rg - 0.5;
	// Manchas de vento: água mais picada e mais lisa, em faixas largas.
	float gust = texture(noise_map, (p - wind * 5.0) * 0.0019).a;
	vec2 tilt = (a * 0.36 + b * 0.68 + c * 0.55 * (1.0 - smoothstep(25.0, 130.0, range))) * calm * (0.65 + 0.8 * gust);
	float near = 1.0 - smoothstep(150.0, 290.0, length(toward.xz));
	vec2 roll = swell_at(p).yz * (0.35 + 0.65 * near) * clamp(depth * 0.6, 0.0, 1.0) * calm;
	vec3 normal = normalize(vec3(tilt.x * 0.55 - roll.x, 1.0, tilt.y * 0.55 - roll.y));
	NORMAL = normalize((VIEW_MATRIX * vec4(normal, 0.0)).xyz);

	// Declive do fundo: separa praia de falésia e estima a distância à margem.
	float slope = 0.02;
	if (depth < 9.0) {
		slope = max(0.02, length(vec2(floor_depth(p + vec2(1.5, 0.0)) - depth, floor_depth(p + vec2(0.0, 1.5)) - depth)) / 1.5);
	}
	// O fundo aparece deslocado com o ponto de vista e com a ondulação.
	vec2 q = p - gaze.xz / max(0.3, gaze.y) * min(depth, 6.0) * 0.6 + tilt * min(depth, 2.0) * 0.8;
	// Pradarias só em algumas zonas; ao longe fundem-se num tom médio, para não salpicar o mar visto do alto.
	float meadow = smoothstep(0.42, 0.60, texture(noise_map, q * 0.0023 + 0.57).b);
	float patches = smoothstep(0.46, 0.70, texture(noise_map, q * 0.0093).r * 0.62 + texture(noise_map, q * 0.041).g * 0.38) * meadow;
	patches = mix(patches, meadow * 0.3, smoothstep(90.0, 520.0, range));
	float grain = texture(noise_map, q * 0.13).b;
	vec3 sandy = vec3(0.36, 0.31, 0.20) * (0.78 + 0.45 * grain);
	vec3 weedy = vec3(0.022, 0.060, 0.040) * (0.5 + 1.3 * grain);
	vec3 bed = mix(sandy, weedy, max(patches, smoothstep(0.24, 0.55, slope) * 0.85));
	float web = 1.0 - smoothstep(0.02, 0.16, abs(texture(noise_map, q * 0.055 + wind * 0.008).r - texture(noise_map, q * 0.043 - wind * 0.006).g));
	bed *= 1.0 + 0.55 * web * (1.0 - smoothstep(0.6, 3.2, depth)) * (1.0 - smoothstep(30.0, 110.0, range));
	vec3 through = exp(-max(depth, 0.0) * vec3(0.62, 0.23, 0.21));
	vec3 scatter = mix(vec3(0.008, 0.095, 0.125), vec3(0.003, 0.028, 0.068), smoothstep(2.0, 13.0, depth));
	vec3 color = bed * through + scatter * (1.0 - through.g);
	color *= 0.9 + 0.2 * gust;

	float froth = texture(noise_map, p * 0.043 + wind * 0.012).g;
	float lace = texture(noise_map, p * 0.29 - wind * 0.02).b;
	float off = max(depth, 0.0) / slope + (froth - 0.5) * 2.6;
	float shallows = 1.0 - smoothstep(1.6, 3.4, depth);
	float edge = (1.0 - smoothstep(0.3, 1.7, off)) * smoothstep(0.24, 0.62, lace + 0.3 * (1.0 - smoothstep(0.0, 0.8, off)));
	// Rebentação em faixas que avançam para a margem, mais forte nas costas a pique.
	float bands = 0.5 + 0.5 * sin(off * 1.15 + sea_time * 1.6 + froth * 7.0);
	float surf = smoothstep(0.62, 0.95, bands) * (1.0 - smoothstep(2.0, 6.0 + 30.0 * slope, off)) * smoothstep(0.34, 0.66, lace)
		* smoothstep(0.40, 0.62, texture(noise_map, p * 0.0071 - wind * 0.004).r + slope * 0.5);
	float caps = smoothstep(0.66, 0.76, texture(noise_map, (p - wind * 4.0) * 0.027).r * (0.55 + 0.75 * gust)) * smoothstep(0.55, 0.75, lace)
		* (1.0 - smoothstep(250.0, 900.0, range)) * 0.55;
	// Linha de espuma e sombra junto ao casco, para se ver onde a água lhe toca.
	float rim = 0.0;
	float under = 0.0;
	vec3 local = (float_inverse * vec4(place, 1.0)).xyz;
	for (int i = 0; i < 2; i++) {
		if (floats[i].z > 0.0 && abs(local.y) < 0.9) {
			vec2 e = (local.xz - floats[i].xy) / floats[i].zw;
			float gap = (pow(pow(abs(e.x), 2.6) + pow(abs(e.y), 2.6), 1.0 / 2.6) - 1.0) * floats[i].z;
			rim = max(rim, (1.0 - smoothstep(0.03, 0.30, gap)) * smoothstep(0.36, 0.62, lace + 0.12 * froth));
			under = max(under, 1.0 - smoothstep(0.0, 0.7, gap));
		}
	}
	color *= 1.0 - 0.45 * under;
	float foam = clamp((edge + surf) * shallows + caps * (1.0 - shallows) + rim * 0.75, 0.0, 1.0);
	ALBEDO = mix(color, vec3(0.80, 0.84, 0.85), foam);
	ROUGHNESS = mix(0.085 + 0.24 * smoothstep(150.0, 2200.0, range), 0.8, foam);
	SPECULAR = mix(0.5, 0.2, foam);
}
#else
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
#endif
