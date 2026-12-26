shader_type spatial;
// Pano das velas do Garajau: o material do modelo, com o bater do pano quando a vela não enche.
// O movimento é só de imagem; o `shake` vem do estado.

uniform vec4 albedo : source_color = vec4(1.0);
uniform sampler2D albedo_map : source_color, hint_default_white;
uniform sampler2D rough_map : hint_default_white;
uniform sampler2D normal_map : hint_normal;
uniform float roughness = 1.0;
uniform float normal_depth = 1.0;
uniform float metallic = 0.0;
// Eixo em torno do qual a vela gira (mastro ou estai), no referencial do nó.
uniform vec3 axis = vec3(0.0, 1.0, 0.0);
uniform float shake = 0.0;
// Fração da flecha do pano: quase plano a meio da passagem de bordo.
uniform float belly = 1.0;

varying float ripple_y;
varying float ripple_z;

void vertex() {
	VERTEX.x *= belly;
	NORMAL = normalize(NORMAL * vec3(1.0, belly, belly));
	// Nada junto à testa, máximo a meio do pano e para a valuma.
	float loose = smoothstep(0.08, 1.2, length(VERTEX - axis * dot(VERTEX, axis)));
	float phase = VERTEX.z * 5.5 + VERTEX.y * 2.3 - TIME * 17.0;
	float high = shake * loose * 0.085;
	VERTEX.x += high * sin(phase) + high * 0.4 * sin(phase * 1.7 + VERTEX.y * 3.1);
	ripple_z = high * (5.5 * cos(phase) + 3.7 * cos(phase * 1.7 + VERTEX.y * 3.1));
	ripple_y = high * (2.3 * cos(phase) + 2.8 * cos(phase * 1.7 + VERTEX.y * 3.1));
	vec3 bent = vec3(0.0, ripple_y, ripple_z) * sign(NORMAL.x) * step(0.5, abs(NORMAL.x));
	NORMAL = normalize(NORMAL - bent);
}

void fragment() {
	ALBEDO = albedo.rgb * texture(albedo_map, UV).rgb;
	ROUGHNESS = roughness * texture(rough_map, UV).g;
	METALLIC = metallic;
	NORMAL_MAP = texture(normal_map, UV).rgb;
	NORMAL_MAP_DEPTH = normal_depth;
}
