shader_type sky;
// Céu dos mundos do M28: atmosfera, nuvens, estrelas, a Terra vista da Lua, Júpiter visto de Europa e a noite.

uniform vec3 zenith : source_color = vec3(0.30, 0.26, 0.26);
uniform vec3 horizon : source_color = vec3(0.80, 0.62, 0.48);
uniform vec3 sun_haze : source_color = vec3(1.0, 0.86, 0.68);
uniform float veil = 0.35;
uniform float cumulus = 0.0;
uniform float stars = 0.0;
uniform float haze = 0.0;
// Brilho do disco do astro que ilumina: Sol de dia, Lua ou planeta à noite.
uniform float disc = 9.0;
uniform vec3 disc_tone : source_color = vec3(1.0, 0.98, 0.94);
// 1 Terra, 2 Júpiter.
uniform int planet = 0;
uniform vec3 planet_at = vec3(-0.42, 0.29, -0.81);
uniform float planet_radius = 0.030;
// Direção da luz do Sol, que define a fase mesmo quando a luz da cena é outra.
uniform vec3 planet_light = vec3(0.5, 0.5, 0.7);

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

float field(vec3 d) {
	// Uma estrela por célula, em três faces de um cubo.
	vec3 a = abs(d);
	vec2 q = a.x > a.y && a.x > a.z ? d.yz / d.x + 9.0 * sign(d.x) : (a.y > a.z ? d.xz / d.y + 27.0 * sign(d.y) : d.xy / d.z + 45.0 * sign(d.z));
	vec2 cell = floor(q * 70.0);
	float pick = grain(cell);
	vec2 at = vec2(grain(cell + 13.1), grain(cell + 37.7)) * 0.7 + 0.15;
	float gap = length(fract(q * 70.0) - at);
	return step(0.86, pick) * pow((pick - 0.86) / 0.14, 5.0) * smoothstep(0.11, 0.02, gap) * 2.4
		+ step(0.86, pick) * smoothstep(0.07, 0.0, gap) * 0.25;
}

vec3 globe(vec3 n, vec3 side, vec3 top, float r) {
	float lit = smoothstep(-0.08, 0.35, dot(n, normalize(planet_light)));
	if (planet == 1) {
		float land = smoothstep(0.50, 0.58, layers(n.xy * 2.3 + n.z * 1.7 + 4.0));
		float cover = smoothstep(0.47, 0.70, layers(vec2(n.x * 2.0 + n.z, n.y * 5.0) + 9.0));
		vec3 tone = mix(vec3(0.02, 0.09, 0.26), vec3(0.17, 0.17, 0.08), land);
		tone = mix(tone, vec3(0.80, 0.84, 0.88), cover) * lit * 1.5;
		return tone + vec3(0.10, 0.24, 0.55) * pow(clamp(r, 0.0, 1.0), 4.0) * lit;
	}
	// Júpiter: cinturas e zonas com turbulência, a Grande Mancha Vermelha e escurecimento do bordo.
	vec3 axis = normalize(top + side * 0.09);
	float latitude = dot(n, axis);
	float longitude = atan(dot(n, side), dot(n, normalize(cross(side, axis))));
	float swirl = layers(vec2(longitude * 3.0, latitude * 14.0)) - 0.5;
	float warped = latitude + 0.055 * swirl + 0.02 * (layers(vec2(longitude * 9.0, latitude * 40.0)) - 0.5);
	float belts = 0.55 * sin(warped * 19.0) + 0.3 * sin(warped * 33.0 + 1.3) + 0.25 * sin(warped * 57.0 + 0.4);
	vec3 tone = mix(vec3(0.62, 0.43, 0.29), vec3(0.93, 0.86, 0.72), smoothstep(-0.35, 0.45, belts));
	tone = mix(tone, vec3(0.45, 0.25, 0.16), smoothstep(0.28, 0.0, abs(abs(warped) - 0.22)) * 0.7);
	tone = mix(tone, vec3(0.52, 0.55, 0.60), smoothstep(0.62, 0.9, abs(latitude)));
	vec2 spot = vec2((longitude + 0.55) * 1.6, (warped + 0.36) * 6.0);
	tone = mix(tone, vec3(0.72, 0.31, 0.18), smoothstep(0.75, 0.35, length(spot) + 0.25 * swirl));
	float limb = sqrt(max(0.0, 1.0 - r));
	return tone * lit * (0.35 + 0.75 * pow(limb, 0.45)) * 1.15 + vec3(0.04, 0.035, 0.03) * (1.0 - lit);
}

void sky() {
	float up = max(EYEDIR.y, 0.0);
	float toward = max(dot(EYEDIR, LIGHT0_DIRECTION), 0.0);
	vec3 color = mix(horizon, zenith, pow(1.0 - exp(-up * 3.4), 0.85));
	color += sun_haze * (0.13 * pow(toward, 5.0) + 0.22 * pow(toward, 40.0));
	vec2 plane = EYEDIR.xz / (up + 0.16);
	float cover = 0.0;
	if (veil > 0.0) {
		float wisps = layers(plane * vec2(0.9, 2.3) + layers(plane * 0.8) * 1.4);
		cover = smoothstep(0.50, 0.80, wisps) * smoothstep(0.03, 0.22, up);
		color = mix(color, horizon * 1.12 + sun_haze * 0.12 * toward, cover * veil);
	}
	if (cumulus > 0.0 && EYEDIR.y > 0.0) {
		// Nuvens baixas: a diferença de densidade na direção do Sol dá a base sombreada.
		vec2 at = EYEDIR.xz / (up + 0.09) * 1.35;
		float body = layers(at + vec2(3.1, 8.7));
		float lit = layers(at + vec2(3.1, 8.7) + LIGHT0_DIRECTION.xz * 0.16);
		float amount = smoothstep(0.52, 0.66, body) * smoothstep(0.015, 0.12, up);
		vec3 shade = mix(zenith * 0.55 + horizon * 0.45, horizon * 1.05 + sun_haze * 0.45, smoothstep(-0.07, 0.09, body - lit));
		color = mix(color, shade, amount * cumulus);
		cover = max(cover, amount);
	}
	color = mix(color, horizon, haze * (1.0 - 0.35 * up));
	if (!AT_CUBEMAP_PASS) {
		color += stars * field(EYEDIR) * vec3(0.95, 0.97, 1.0) * (1.0 - cover);
		if (planet > 0) {
			vec3 at = normalize(planet_at);
			vec3 side = normalize(cross(vec3(0.0, 1.0, 0.0), at));
			vec3 top = cross(at, side);
			vec2 q = vec2(dot(EYEDIR, side), dot(EYEDIR, top)) / planet_radius;
			float r = dot(q, q);
			if (r < 1.3 && dot(EYEDIR, at) > 0.0 && EYEDIR.y > -0.02) {
				vec3 n = normalize(side * q.x + top * q.y - at * sqrt(max(0.0, 1.0 - r)));
				color = mix(color, globe(n, side, top, r), 1.0 - smoothstep(0.985, 1.015, r));
			}
		}
		color += disc_tone * disc * smoothstep(0.99992, 0.99996, toward) * (1.0 - cover * 0.8);
		color += disc_tone * min(1.0, stars + 0.2) * disc * (0.04 * pow(toward, 900.0) + 0.006 * pow(toward, 60.0));
	}
	COLOR = color;
}
