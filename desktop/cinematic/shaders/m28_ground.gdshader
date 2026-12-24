shader_type spatial;
// Terreno dos mundos do M28. Três grelhas usam este sombreador: a do motor e duas exteriores.
// A altura vem de uma textura da própria grelha. As normais lêem-se por fragmento, com mapas mip,
// para o sombreado não mudar com o nível de detalhe. Os vértices com UV.x = 1 formam a saia.
render_mode diffuse_burley;

uniform highp sampler2D heights : filter_linear_mipmap, repeat_disable;
uniform sampler2D normals : filter_linear_mipmap_anisotropic, repeat_disable;
uniform sampler2D sand_map : filter_linear_mipmap, repeat_disable;
uniform sampler2D mask_map : filter_linear_mipmap, repeat_disable;
uniform sampler2D contact_map : filter_linear_mipmap, repeat_disable;
uniform sampler2D noise_map : filter_linear_mipmap, repeat_enable;
uniform sampler2D crust_color : source_color, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D crust_normal : hint_normal, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D crust_rough : filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D sand_color : source_color, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D sand_normal : hint_normal, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D sand_rough : filter_linear_mipmap_anisotropic, repeat_enable;

// Grelha desta camada e meia largura da zona conduzível.
uniform int SIZE = 1025;
uniform float STEP = 0.375;
uniform float SPAN = 192.0;
uniform float HALF = 192.0;
uniform float contact_share = 0.0;

uniform vec3 crust_low : source_color;
uniform vec3 crust_high : source_color;
uniform vec3 sand_low : source_color;
uniform vec3 sand_high : source_color;
uniform vec3 strata_low : source_color;
uniform vec3 strata_middle : source_color;
uniform vec3 strata_high : source_color;
uniform vec3 patch_tone : source_color;
uniform float patch_share = 0.0;
uniform vec3 moss : source_color;
uniform float moss_share = 0.0;
uniform float snow_line = 100000.0;
// 1 em mundos sem ar: sem ondulação de vento.
uniform float bare = 0.0;
uniform float bedding = 1.0;
uniform float ripples = 1.0;
uniform float ice = 0.0;
// Variação ampla de tom, para mundos de dunas uniformes vistos do ar.
uniform float mottle = 0.0;

// Betão e estradas da base costeira, em coordenadas da cena (x, z).
uniform float coast = 0.0;
uniform vec4 pads[2];
uniform vec4 apron;
uniform vec4 roads[10];
uniform int road_count = 0;

// Vale alpino: água, estrada de gravilha e chão da floresta. Canais: distância à água, à estrada e floresta.
// m28_world.gd define ALPINE só na serra, para os outros mundos não pagarem por este ramo.
#ifdef ALPINE
uniform sampler2D feature_map : filter_linear_mipmap, repeat_disable;
#endif

instance uniform float drop = 1.0;

varying vec3 place;

float level(ivec2 at) {
	return texelFetch(heights, clamp(at, ivec2(0), ivec2(SIZE - 1)), 0).r;
}

void vertex() {
	place = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	ivec2 at = ivec2(floor(vec2(place.x + SPAN, SPAN - place.z) / STEP + 0.5));
	place.y = level(at);
	float dx = level(at - ivec2(1, 0)) - level(at + ivec2(1, 0));
	float dz = level(at + ivec2(0, 1)) - level(at - ivec2(0, 1));
	VERTEX.y = place.y - UV.x * drop;
	NORMAL = normalize(vec3(dx, 2.0 * STEP, dz));
}

vec4 noise(vec2 p) {
	return texture(noise_map, p);
}

vec3 detail(sampler2D map, vec2 fine, vec2 coarse, float mixing) {
	vec2 n = mix(texture(map, fine).xy, texture(map, coarse).xy, mixing) * 2.0 - 1.0;
	return vec3(n.x, 0.0, n.y);
}

float box_distance(vec2 p, vec4 box) {
	return length(max(abs(p - box.xy) - box.zw, vec2(0.0)));
}

// Linha de meia largura `w` com os bordos filtrados pela pegada do fragmento.
float stripe(float d, float w, float blur) {
	return 1.0 - smoothstep(w - blur, w + blur, abs(d));
}

void fragment() {
	vec2 p = place.xz;
	vec2 grid = vec2(p.x + SPAN, SPAN - p.y) / STEP;
	vec3 baked = texture(normals, grid / float(SIZE)).rgb * 2.0 - 1.0;
	vec3 face = normalize(vec3(baked.r, baked.b, baked.g));
	// As máscaras e a areia têm resoluções próprias; as amostras coincidem com os nós da grelha.
	vec2 across_layer = grid / float(SIZE - 1);
	float mask_side = float(textureSize(mask_map, 0).x);
	float sand_side = float(textureSize(sand_map, 0).x);
	vec2 mask_uv = across_layer * (1.0 - 1.0 / mask_side) + 0.5 / mask_side;
	vec2 sand_uv = across_layer * (1.0 - 1.0 / sand_side) + 0.5 / sand_side;
	float depth = -VERTEX.z;
	float far = smoothstep(18.0, 90.0, depth);
	vec4 broad_noise = noise(p * 0.0041);
	vec4 mid_noise = noise(p * 0.023 + broad_noise.rg * 0.12);
	vec4 fine_noise = noise(p * 0.11 + mid_noise.ba * 0.035);
	float broad = clamp((mid_noise.r - 0.5) * 1.5 + 0.5, 0.0, 1.0);
	float patchy = clamp((fine_noise.g - 0.5) * 1.6 + 0.5, 0.0, 1.0);

	// Concavidades: comparação com a média do terreno em volta, a duas escalas.
	vec2 uv = (grid + 0.5) / float(SIZE);
	float here = textureLod(heights, uv, 0.0).r;
	float hollow = clamp((textureLod(heights, uv, 3.0).r - here) / (7.0 * STEP), 0.0, 1.0);
	float basin = clamp((textureLod(heights, uv, 5.0).r - here) / (30.0 * STEP), 0.0, 1.0);
	float shade = 1.0 - min(0.55, hollow * 0.8 + basin * 0.7);
	if (contact_share > 0.5) {
		float side = float(textureSize(contact_map, 0).x);
		shade *= texture(contact_map, grid / float(SIZE - 1) * (1.0 - 1.0 / side) + 0.5 / side).r;
	}

	// Onde há manchas de tom, o bordo da areia serpenteia um pouco, para as dunas não parecerem riscas.
	vec2 waver = vec2(0.0);
	if (mottle > 0.0) {
		waver = mottle * ((noise(p * 0.009).rg - 0.5) * 9.0 + (noise(p * 0.0031 + 0.17).ba - 0.5) * 16.0) / (2.0 * SPAN) * vec2(1.0, -1.0);
	}
	float loose = texture(sand_map, sand_uv + waver).r;
	loose = smoothstep(0.22, 0.78, loose + (patchy - 0.5) * 0.35);
	// Lençóis de areia que cobrem as cristas ou os corredores: as dunas deixam de ser riscas iguais.
	if (mottle > 0.0) {
		float sheet = mottle * smoothstep(0.46, 0.68, noise(p * 0.0043 + 0.55).g + 0.22 * (noise(p * 0.019).r - 0.5));
		loose = mix(loose, smoothstep(0.35, 0.65, noise(p * 0.0021 + 0.3).a), sheet);
	}
	float own = texture(mask_map, mask_uv).r;
	vec3 ground_x = dFdx(place);
	vec3 ground_y = dFdy(place);
#ifdef CLIFFS
	// No topo de uma falésia a normal lida por posição ainda é a do planalto. A do triângulo corrige-o.
	vec3 flat_face = normalize(cross(ground_y, ground_x));
	float wall_share = smoothstep(0.45, 0.70, (1.0 - abs(flat_face.y)) - (1.0 - face.y));
	face = normalize(mix(face, flat_face * sign(flat_face.y + 1e-5), wall_share));
	loose *= 1.0 - wall_share;
#endif
	float steep = 1.0 - face.y;
	float rock = smoothstep(0.13, 0.38, steep + (patchy - 0.5) * 0.12);

	vec2 fine = p / 1.9;
	vec2 coarse = mat2(vec2(0.83, 0.56), vec2(-0.56, 0.83)) * p / 7.3;
	float blend = 0.25 + 0.55 * max(far, patchy * 0.6);
	vec3 crust = mix(texture(crust_color, fine).rgb, texture(crust_color, coarse).rgb, blend);
	// Sem ar não há ondulações de vento: o regolito solto usa a digitalização da crosta.
	vec3 dune = bare > 0.5 ? crust * 0.96 : mix(texture(sand_color, p / 1.3).rgb, texture(sand_color, coarse).rgb, blend);
	// As digitalizações dão o detalhe; a cor local segue uma paleta comum.
	const vec3 LUMA = vec3(0.2126, 0.7152, 0.0722);
	float crust_light = dot(crust, LUMA);
	float dune_light = dot(dune, LUMA);
	vec3 crust_tone = mix(crust_low, crust_high, broad * 0.8 + patchy * 0.2);
	vec3 dune_tone = mix(sand_low, sand_high, broad * 0.75 + patchy * 0.25);
	crust = crust_tone * clamp(0.45 + crust_light * 1.55, 0.3, 1.45);
	dune = dune_tone * clamp(0.62 + dune_light * 0.95, 0.4, 1.4);
	vec3 color = mix(crust, dune, loose);
	color = mix(color, patch_tone * (0.5 + 1.3 * mix(crust_light, dune_light, loose)), own * patch_share * (0.55 + 0.45 * patchy));
	// Manchas amplas, visíveis do ar, onde a repetição das texturas se notaria.
	float ravine = broad_noise.b * 0.6 + mid_noise.g * 0.4;
	color *= mix(0.95, 0.83, far) + mix(0.10, 0.34, far) * ravine;

	color *= 1.0 + mottle * ((noise(p * 0.0067 + 0.4).r - 0.5) * 1.3 + (noise(p * 0.019).b - 0.5) * 0.7);

	float rough = mix(0.72 + 0.25 * texture(crust_rough, fine).r, 0.80 + 0.18 * texture(sand_rough, p / 1.3).r, loose);
	float specular = 0.28;
	vec3 bump = mix(detail(crust_normal, fine, coarse, blend), detail(sand_normal, p / 1.3, coarse, blend) * 0.7, loose * (1.0 - bare));

	// Rocha: projeção nos dois planos verticais, para a textura não escorrer pela parede.
	if (rock > 0.002) {
		vec2 side = abs(face.xz);
		side = side * side / max(1e-4, dot(side * side, vec2(1.0)));
		const float TEXEL = 1.0 / 2.6;
		vec3 wall = textureGrad(crust_color, place.zy * TEXEL, ground_x.zy * TEXEL, ground_y.zy * TEXEL).rgb * side.x
			+ textureGrad(crust_color, place.xy * TEXEL, ground_x.xy * TEXEL, ground_y.xy * TEXEL).rgb * side.y;
		vec2 tilt_x = textureGrad(crust_normal, place.zy * TEXEL, ground_x.zy * TEXEL, ground_y.zy * TEXEL).xy * 2.0 - 1.0;
		vec2 tilt_z = textureGrad(crust_normal, place.xy * TEXEL, ground_x.xy * TEXEL, ground_y.xy * TEXEL).xy * 2.0 - 1.0;

		// Camadas de espessura e tom irregulares; a amostragem com mapas mip não cintila ao longe.
		float warped = place.y + 2.2 * (noise(p * 0.0017).a - 0.5) + 0.18 * (mid_noise.b - 0.5);
		float beds = noise(vec2(warped * 0.0125, 0.31)).r;
		float fine_beds = noise(vec2(warped * 0.047, 0.73)).g;
		float ledge = noise(vec2(warped * 0.11, 0.13)).b;
		float runs = noise(vec2((p.x + p.y) * 0.011, warped * 0.0016)).a * 0.65 + noise(vec2((p.x - p.y) * 0.037, warped * 0.004)).r * 0.35;
		// Juntas verticais que partem as camadas em blocos.
		float joint = smoothstep(0.022, 0.0, abs(noise(vec2((p.x + p.y * 0.83) * 0.021, warped * 0.0009)).g - 0.5)) * (1.0 - far * 0.6);
		vec3 layered = mix(strata_low, strata_middle, smoothstep(0.36, 0.62, beds));
		layered = mix(layered, strata_high, smoothstep(0.55, 0.74, fine_beds) * 0.55);
		layered *= 0.78 + 0.22 * smoothstep(0.30, 0.48, ledge) + 0.42 * (runs - 0.5);
		layered *= 1.0 - 0.16 * joint;
		vec3 massive = mix(strata_low, strata_middle, mid_noise.g) * (0.82 + 0.36 * fine_noise.r);
		vec3 stone = mix(massive, layered, bedding * 0.85);
		stone *= 0.45 + 1.55 * dot(wall, LUMA);
		color = mix(color, stone, rock);
		vec3 across = vec3(0.0, tilt_x.y, tilt_x.x) * side.x + vec3(tilt_z.x, tilt_z.y, 0.0) * side.y;
		across.y += (ledge - 0.5) * 0.9 * bedding;
		bump = mix(bump, across, rock);
		rough = mix(rough, 0.86, rock);
	}

	float green = moss_share * smoothstep(0.50, 0.82, mid_noise.a * 0.55 + fine_noise.b * 0.45 + 0.35 * (broad_noise.g - 0.5))
		* (1.0 - smoothstep(0.08, 0.20, steep));
	color = mix(color, moss * (0.25 + 0.9 * crust_light + 0.7 * noise(p * 0.71).r), green * 0.62);
	// A neve fica nas rampas suaves; as arestas íngremes deixam ver a rocha.
	float white = smoothstep(snow_line, snow_line + 220.0, place.y + 190.0 * (broad_noise.r - 0.5) + 130.0 * (mid_noise.g - 0.5) - 620.0 * steep);
	color = mix(color, vec3(0.80, 0.84, 0.90), white);

	// Ondulação fina da areia; desaparece antes de ficar abaixo de um píxel.
	float phase = (p.x * 0.93 - p.y * 0.36 + 0.9 * (noise(p * 0.011).r - 0.5)) * 6.2831 / 0.23;
	float ripple_fade = (1.0 - smoothstep(0.45, 1.4, fwidth(phase))) * ripples * (1.0 - bare) * loose * (1.0 - rock)
		* smoothstep(0.40, 0.62, mid_noise.r);
	bump += vec3(0.93, 0.0, -0.36) * cos(phase) * ripple_fade * 0.17;
	color *= 1.0 + 0.055 * sin(phase) * ripple_fade;

	if (ice > 0.5) {
		// Placas com geada, gelo liso recongelado nas fendas e manchas avermelhadas de sais.
		// Parte das fendas está coberta de geada, para as placas não parecerem um favo regular.
		float bared = mix(0.05, 1.0, smoothstep(0.40, 0.62, noise(p * 0.0071 + 0.21).g))
			* mix(1.0, smoothstep(0.34, 0.56, noise(p * 0.0024 + 0.43).b), 0.75);
		float frozen = smoothstep(0.35, 0.75, texture(sand_map, sand_uv).r + (patchy - 0.5) * 0.25) * (1.0 - rock) * bared;
		vec3 gaze = normalize((INV_VIEW_MATRIX * vec4(normalize(VERTEX), 0.0)).xyz);
		// Veios vistos através da superfície, deslocados com o ponto de vista.
		vec2 below = p - gaze.xz / max(0.25, -gaze.y) * 1.1;
		float veins = smoothstep(0.035, 0.0, abs(noise(below * 0.047).g - 0.5)) + 0.6 * smoothstep(0.03, 0.0, abs(noise(below * 0.11).b - 0.5));
		float clouds = noise(below * 0.019).r;
		vec3 plate = mix(crust_low, crust_high, broad) * (0.80 + 0.34 * crust_light + 0.25 * (patchy - 0.5));
		vec3 glass = mix(sand_low, sand_high, smoothstep(0.35, 0.68, clouds)) + vec3(0.09, 0.15, 0.18) * veins * (1.0 - 0.7 * far);
		vec3 cold = mix(plate, glass, frozen);
		cold = mix(cold, strata_low * (0.7 + 0.6 * fine_noise.r), rock * 0.8);
		float crack = smoothstep(0.03, 0.0, abs(noise(p * 0.064 + mid_noise.rg * 0.2).a - 0.5)) * (1.0 - far);
		cold *= 1.0 - 0.14 * crack;
		// Lineamentos longos e finos que atravessam várias placas. Só imagem.
		float lineae = 0.0;
		for (int i = 0; i < 3; i++) {
			float turn = 0.45 + 1.13 * float(i);
			vec2 way = vec2(cos(turn), sin(turn));
			float across = dot(p, way) + 34.0 * (noise(p * 0.0023 + float(i) * 0.37).a - 0.5);
			float near_line = abs(mod(across + 61.0 * float(i), 173.0) - 86.5);
			float wide = 0.9 + 0.7 * float(i);
			float blur = fwidth(across);
			lineae = max(lineae, (1.0 - smoothstep(wide - blur, wide + blur + 0.4, near_line)) * (0.45 + 0.55 * noise(p * 0.011 + float(i)).r));
		}
		float stain = max(own * (0.55 + 0.7 * smoothstep(0.30, 0.70, noise(p * 0.0093).b)) + 0.10 * (fine_noise.r - 0.5) * step(0.05, own), lineae * 0.55);
		// Zonas largas de gelo mais novo e mais antigo.
		cold *= 0.80 + 0.42 * noise(p * 0.0019 + 0.11).r + 0.16 * (noise(p * 0.0083).g - 0.5);
		cold = mix(cold, patch_tone * (0.65 + 0.7 * crust_light), clamp(stain * patch_share, 0.0, 0.9));
		float grazing = pow(1.0 - clamp(dot(face, -gaze), 0.0, 1.0), 4.0);
		color = cold + vec3(0.05, 0.11, 0.19) * grazing;
		rough = mix(mix(0.46, 0.66, rock), 0.13 + 0.2 * stain, frozen);
		specular = mix(0.42, 0.62, frozen);
		bump *= mix(0.55, 0.16, frozen);
		EMISSION = sand_low * frozen * 0.012;
	}

	if (coast > 0.5) {
		// Areia molhada junto à água e matos baixos no interior.
		float wet = (1.0 - smoothstep(0.16, 0.62, place.y + 0.25 * (patchy - 0.5)));
		color = mix(color, color * vec3(0.52, 0.50, 0.47), wet);
		rough = mix(rough, 0.22, wet);
		float ragged = fine_noise.r + 0.4 * (mid_noise.b - 0.5) + 0.3 * (noise(p * 0.55).g - 0.5);
		float brush = smoothstep(0.15, 0.7, own + 0.6 * (patchy - 0.5)) * (1.0 - loose * 0.6) * smoothstep(0.7, 1.6, place.y)
			* smoothstep(0.30, 0.66, ragged);
		color = mix(color, moss * (0.7 + 0.6 * mix(noise(p * 0.45).b, fine_noise.a, 0.5)), brush * 0.75);
		// Encostas do interior cobertas de mato, para a serra não parecer deserto.
		float wooded = smoothstep(5.0, 26.0, place.y) * smoothstep(0.34, 0.62, 0.55 * broad_noise.g + 0.45 * mid_noise.r) * (1.0 - rock);
		color = mix(color, moss * (0.8 + 0.5 * mid_noise.a), wooded * 0.72);
		// Medido fora do ramo: dentro dele a derivada é indefinida no bordo e pintava píxeis soltos de asfalto.
		float blur = max(0.02, fwidth(p.x) + fwidth(p.y));
		if (max(abs(p.x), abs(p.y)) < 150.0) {
			float pad = 1e5;
			vec2 local = vec2(0.0);
			float half_pad = 1.0;
			for (int i = 0; i < 2; i++) {
				float d = box_distance(p, pads[i]);
				if (d < pad) {
					pad = d;
					local = p - pads[i].xy;
					half_pad = pads[i].z;
				}
			}
			float road = 1e5;
			float along = 0.0;
			for (int i = 0; i < road_count; i++) {
				vec2 a = roads[i].xy;
				vec2 ab = roads[i].zw - a;
				float t = clamp(dot(p - a, ab) / dot(ab, ab), 0.0, 1.0);
				float d = length(p - a - ab * t);
				if (d < road) {
					road = d;
					along = t * length(ab);
				}
			}
			float yard = box_distance(p, apron);
			float concrete = max(1.0 - smoothstep(0.0, blur, pad - 0.02), 1.0 - smoothstep(0.0, blur, yard - 0.02));
			float asphalt = (1.0 - smoothstep(3.2 - blur, 3.2 + blur, road)) * (1.0 - concrete);
			float shoulder = (1.0 - smoothstep(3.6, 5.4, road + 1.4 * (patchy - 0.5))) * (1.0 - asphalt) * (1.0 - concrete);
			color = mix(color, color * 0.78 + vec3(0.05, 0.045, 0.04), shoulder);
			if (concrete + asphalt > 0.001) {
				float grime = mid_noise.g * 0.5 + noise(p * 0.17).r * 0.5;
				float speck = noise(p * 1.9).g;
				vec3 slab = vec3(0.23, 0.225, 0.21) * (0.70 + 0.55 * grime + 0.20 * speck);
				vec2 seams = abs(fract(p / 5.0 + 0.5) - 0.5) * 5.0;
				slab *= 1.0 - 0.45 * (1.0 - smoothstep(0.025, 0.025 + blur, min(seams.x, seams.y)));
				if (pad < 0.5) {
					float r = length(local);
					float white_paint = max(stripe(max(abs(local.x), abs(local.y)) - half_pad + 1.1, 0.28, blur),
						stripe(r - half_pad * 0.56, 0.30, blur));
					float yellow_paint = max(stripe(r - half_pad * 0.18, 0.35, blur),
						stripe(min(abs(local.x), abs(local.y)), 0.22, blur) * step(half_pad * 0.26, r) * step(r, half_pad * 0.46));
					float soot = smoothstep(half_pad * 0.5, 0.0, r + 5.0 * (mid_noise.r - 0.5));
					slab *= 1.0 - 0.55 * soot;
					slab = mix(slab, vec3(0.62, 0.62, 0.59) * (0.75 + 0.35 * speck), white_paint * 0.92);
					slab = mix(slab, vec3(0.66, 0.46, 0.05) * (0.75 + 0.35 * speck), yellow_paint * 0.92);
				}
				vec3 tar = vec3(0.075, 0.073, 0.072) * (0.7 + 0.6 * grime + 0.5 * speck);
				float dashes = stripe(road, 0.09, blur) * step(fract(along / 6.0), 0.55);
				tar = mix(tar, vec3(0.78, 0.66, 0.20), dashes);
				tar = mix(tar, vec3(0.75, 0.75, 0.72), stripe(road - 2.85, 0.08, blur));
				color = mix(color, mix(slab, tar, asphalt), max(concrete, asphalt));
				rough = mix(rough, mix(0.78, 0.66, asphalt) - 0.2 * (1.0 - grime), max(concrete, asphalt));
				bump *= 1.0 - 0.85 * max(concrete, asphalt);
				shade = mix(shade, 1.0, max(concrete, asphalt) * 0.6);
			}
		}
	}

#ifdef ALPINE
	{
		float side_f = float(textureSize(feature_map, 0).x);
		vec3 field = texture(feature_map, across_layer * (1.0 - 1.0 / side_f) + 0.5 / side_f).rgb;
		// Acima da linha das árvores o prado dá lugar a pedra e a erva queimada.
		float high = smoothstep(75.0, 190.0, place.y + 70.0 * (mid_noise.r - 0.5));
		vec3 tundra = mix(strata_low, strata_high, patchy) * (0.6 + 0.9 * crust_light);
		color = mix(color, tundra, high * (1.0 - rock) * 0.8 * (1.0 - white));
		// Tufos de erva mais escura, terra à vista e flores junto à câmara.
		float meadow = (1.0 - rock) * (1.0 - high) * (1.0 - loose * 0.8);
		float clumps = smoothstep(0.45, 0.68, noise(p * 0.047 + mid_noise.rg * 0.2).b);
		float herbs = smoothstep(0.52, 0.72, noise(p * 0.19).a);
		color *= 1.0 - meadow * (0.24 * clumps + 0.18 * herbs) * (1.0 - smoothstep(150.0, 600.0, depth) * 0.6);
		color = mix(color, vec3(0.20, 0.15, 0.09) * (0.6 + crust_light), meadow * smoothstep(0.66, 0.80, noise(p * 0.029 + 0.63).r) * 0.55);
		float bloom = smoothstep(0.80, 0.86, noise(p * 2.3).r) * smoothstep(0.55, 0.72, noise(p * 0.031).g);
		color = mix(color, mix(vec3(0.75, 0.68, 0.14), vec3(0.80, 0.80, 0.76), step(0.5, mid_noise.b)),
			bloom * meadow * (1.0 - smoothstep(12.0, 36.0, depth)) * 0.6);
		// Copas vistas de longe, onde as árvores já não se desenham.
		float wood = field.b * (1.0 - rock * 0.6) * (1.0 - white);
		float crowns = smoothstep(0.38, 0.66, noise(p * 0.047).r * 0.55 + noise(p * 0.21).g * 0.45);
		vec3 floor_tone = moss * (0.42 + 0.5 * fine_noise.a + 0.55 * crowns);
		color = mix(color, floor_tone, wood * 0.88);
		float gravel = 1.0 - smoothstep(2.0, 2.9, field.g * 16.0 + 0.9 * (patchy - 0.5));
		color = mix(color, vec3(0.30, 0.26, 0.20) * (0.75 + 0.5 * noise(p * 0.9).g + 0.25 * fine_noise.r), gravel * 0.9);
		rough = mix(rough, 0.9, gravel);
		float gap = (field.r - 0.5) * 16.0 + 0.9 * (fine_noise.g - 0.5) + 0.35 * (noise(p * 0.6).r - 0.5);
		// Margem escura e húmida.
		float damp = (1.0 - smoothstep(0.0, 2.4, gap)) * (1.0 - gravel);
		color *= 1.0 - 0.34 * damp;
		float wet = 1.0 - smoothstep(-0.35, 0.25, gap);
		if (wet > 0.001) {
			float deep = smoothstep(0.3, 7.0, -gap);
			vec3 water = mix(vec3(0.055, 0.125, 0.105), vec3(0.006, 0.040, 0.062), deep);
			water = mix(water, color * vec3(0.30, 0.42, 0.40), (1.0 - smoothstep(0.0, 2.2, -gap)) * 0.65);
			float calm = 1.0 - smoothstep(60.0, 700.0, depth) * 0.85;
			vec2 flow = vec2(0.02, -0.10) * TIME;
			vec2 a = noise((p + flow * 9.0) * 0.031).rg - 0.5;
			vec2 b = noise((p - flow.yx * 5.0) * 0.113).ba - 0.5;
			vec2 tilt = (a * 0.30 + b * 0.16) * calm;
			// Espuma no vau e junto às pedras da margem.
			float shoal = 1.0 - smoothstep(2.0, 16.0, abs(-p.y - 149.0));
			float foam = shoal * smoothstep(0.52, 0.78, noise(p * 0.19 + flow * 1.7).g);
			color = mix(color, mix(water, vec3(0.62, 0.68, 0.70), foam * 0.8), wet);
			rough = mix(rough, mix(0.06 + 0.14 * (1.0 - calm), 0.6, foam), wet);
			specular = mix(specular, 0.5, wet);
			face = normalize(mix(face, vec3(0.0, 1.0, 0.0), wet));
			bump = mix(bump, vec3(tilt.x, 0.0, tilt.y), wet);
			shade = mix(shade, 1.0, wet);
		}
	}
#endif

	// Relevo fino das encostas distantes, abaixo da resolução da grelha.
	float lump = noise(p * 0.0017 + 0.5).a;
	bump.x += (noise(p * 0.0061).r - noise(p * 0.0061 + vec2(0.012, 0.0)).r) * 1.6 * smoothstep(150.0, 500.0, depth) * (0.5 + lump) * (1.0 - ice);
	bump.z += (noise(p * 0.0061).r - noise(p * 0.0061 + vec2(0.0, 0.012)).r) * 1.6 * smoothstep(150.0, 500.0, depth) * (0.5 + lump) * (1.0 - ice);

	ALBEDO = color * mix(1.0, shade, 0.55);
	AO = shade;
	AO_LIGHT_AFFECT = 0.25;
	vec3 shaded = normalize(face + (bump - face * dot(bump, face)) * mix(1.0, 0.45, far));
	NORMAL = normalize((VIEW_MATRIX * vec4(shaded, 0.0)).xyz);
	ROUGHNESS = clamp(rough, 0.05, 1.0);
	SPECULAR = specular;
}
