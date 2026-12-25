shader_type spatial;
// Terreno comum ao motor. A altura vem da grelha do ficheiro, sem reamostragem.
render_mode diffuse_burley;

uniform bool inner = true;
uniform highp sampler2D heights : filter_nearest, repeat_disable;
uniform sampler2D sand_map : filter_linear, repeat_disable;
uniform sampler2D crust_color : source_color, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D crust_normal : hint_normal, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D crust_rough : filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D sand_color : source_color, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D sand_normal : hint_normal, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D sand_rough : filter_linear_mipmap_anisotropic, repeat_enable;

const int SIZE = 769;
const float STEP = 0.25;
const float HALF = 96.0;

varying vec3 place;
varying vec3 slope;

float level(ivec2 at) {
	at = clamp(at, ivec2(0), ivec2(SIZE - 1));
	vec2 raw = floor(texelFetch(heights, at, 0).rg * 255.0 + 0.5);
	float value = raw.x + raw.y * 256.0;
	return (value > 32767.5 ? value - 65536.0 : value) * 0.001;
}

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

void vertex() {
	place = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	slope = (MODEL_NORMAL_MATRIX * NORMAL);
	if (inner) {
		ivec2 at = ivec2(floor(vec2(place.x + HALF, HALF - place.z) / STEP + 0.5));
		place.y = level(at);
		float dx = level(at - ivec2(1, 0)) - level(at + ivec2(1, 0));
		float dz = level(at + ivec2(0, 1)) - level(at - ivec2(0, 1));
		slope = normalize(vec3(dx, 2.0 * STEP, dz));
		// Junto ao limite, a normal exterior evita uma aresta visível.
		VERTEX.y = place.y;
		NORMAL = slope;
	}
}

vec3 detail(sampler2D normals, vec2 fine, vec2 coarse, float mixing) {
	vec2 n = mix(texture(normals, fine).xy, texture(normals, coarse).xy, mixing) * 2.0 - 1.0;
	return vec3(n.x, 0.0, n.y);
}

void fragment() {
	vec2 p = place.xz;
	vec3 face = normalize(slope);
	float broad = cloud(p * 0.031);
	float patchy = cloud(p * 0.17 + broad * 1.7);
	float far = smoothstep(18.0, 90.0, -VERTEX.z);
	float outside = smoothstep(80.0, 96.0, max(abs(p.x), abs(p.y)));
	vec2 grid = vec2(p.x + HALF, HALF - p.y) / STEP + 0.5;
	float loose = texture(sand_map, grid / float(SIZE)).r;
	loose = mix(loose, 0.62 + 0.3 * broad, outside);
	loose = smoothstep(0.22, 0.78, loose + (patchy - 0.5) * 0.35);
	float steep = 1.0 - face.y;
	float rock = smoothstep(0.24, 0.42, steep + (patchy - 0.5) * 0.08) * smoothstep(5.0, 11.0, place.y);

	vec2 fine = p / 1.9;
	vec2 coarse = mat2(vec2(0.83, 0.56), vec2(-0.56, 0.83)) * p / 7.3;
	float blend = 0.25 + 0.55 * max(far, patchy * 0.6);
	vec3 crust = mix(texture(crust_color, fine).rgb, texture(crust_color, coarse).rgb, blend);
	vec3 dune = mix(texture(sand_color, p / 1.3).rgb, texture(sand_color, coarse).rgb, blend);
	// As digitalizações dão o detalhe; a cor local segue uma paleta comum.
	float crust_light = dot(crust, vec3(0.2126, 0.7152, 0.0722));
	float dune_light = dot(dune, vec3(0.2126, 0.7152, 0.0722));
	vec3 crust_tone = mix(vec3(0.43, 0.355, 0.29), vec3(0.66, 0.575, 0.48), broad * 0.6 + patchy * 0.4);
	vec3 dune_tone = mix(vec3(0.38, 0.205, 0.125), vec3(0.54, 0.325, 0.205), broad * 0.5 + patchy * 0.5);
	crust = crust_tone * clamp(0.45 + crust_light * 1.55, 0.3, 1.45);
	dune = dune_tone * clamp(0.62 + dune_light * 0.95, 0.4, 1.4);
	vec3 color = mix(crust, dune, loose);

	// Estratos nas encostas íngremes do exterior.
	float warped = place.y + 1.7 * cloud(p * 0.05) + 0.5 * cloud(p * 0.31);
	float beds = 0.5 + 0.5 * sin(warped * 1.15 + 2.0 * sin(warped * 0.23));
	float thin = 0.5 + 0.5 * sin(warped * 5.3 + cloud(p * 0.4) * 2.0);
	vec3 strata = mix(vec3(0.27, 0.115, 0.07), vec3(0.53, 0.30, 0.18), beds);
	strata = mix(strata, vec3(0.60, 0.43, 0.30), smoothstep(0.82, 1.0, beds) * 0.6);
	strata *= 0.80 + 0.22 * thin + 0.25 * (cloud(vec2(p.x + p.y, place.y * 0.6) * 0.5) - 0.5);
	color = mix(color, strata, rock);

	// Ondulação fina da areia, alinhada com o relevo gravado.
	float phase = (p.x * 0.93 - p.y * 0.36 + 0.9 * cloud(p * 0.23)) * 6.2831 / 0.21;
	float near = 1.0 - smoothstep(5.0, 26.0, -VERTEX.z);
	float ripple = cos(phase) * loose * near * (1.0 - rock) * smoothstep(0.35, 0.65, cloud(p * 0.12 + 7.0));
	color *= 1.0 + 0.05 * sin(phase) * loose * near;
	ALBEDO = color;

	vec3 bump = mix(detail(crust_normal, fine, coarse, blend), detail(sand_normal, p / 1.3, coarse, blend) * 0.7, loose);
	bump += vec3(0.93, 0.0, -0.36) * ripple * 0.16;
	bump += vec3(cos(warped * 5.3), 0.0, sin(warped * 3.1)) * 0.10 * rock;
	vec3 shaded = normalize(face + (bump - face * dot(bump, face)) * mix(1.0, 0.45, far));
	NORMAL = normalize((VIEW_MATRIX * vec4(shaded, 0.0)).xyz);
	ROUGHNESS = mix(0.72 + 0.25 * texture(crust_rough, fine).r, 0.80 + 0.18 * texture(sand_rough, p / 1.3).r, loose);
	SPECULAR = 0.28;
}
