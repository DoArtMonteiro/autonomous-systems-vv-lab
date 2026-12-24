extends Node3D

const PAINT = Color("e28b35")
const DARK = Color("22292c")
const METAL = Color("879298")
const WHITE = Color("f5edcf")
var wheels: Array[Node3D] = []

func part(parent: Node3D, mesh: Mesh, pos: Vector3, color: Color) -> MeshInstance3D:
	var m := MeshInstance3D.new()
	m.mesh = mesh
	var mat := StandardMaterial3D.new()
	mat.albedo_color = color
	mat.metallic = 0.35 if color == METAL else 0.12
	mat.roughness = 0.58
	m.material_override = mat
	parent.add_child(m)
	m.position = pos
	return m

func box(parent: Node3D, pos: Vector3, size: Vector3, color: Color) -> MeshInstance3D:
	var mesh := BoxMesh.new()
	mesh.size = size
	return part(parent,mesh,pos,color)

func drum(parent: Node3D,pos: Vector3,r: float,width: float,color: Color) -> void:
	var mesh := CylinderMesh.new()
	mesh.top_radius = r
	mesh.bottom_radius = r
	mesh.height = width
	mesh.radial_segments = 24
	part(parent,mesh,pos,color).rotation.z = PI/2

func _ready() -> void:
	var shadow := PlaneMesh.new()
	shadow.size = Vector2(3.9,4.6)
	var shader := Shader.new()
	shader.code = """
shader_type spatial;
render_mode unshaded, shadows_disabled, depth_draw_never;
void fragment() {
	vec2 d = abs(UV - vec2(0.5)) * 2.0;
	ALBEDO = vec3(0.024,0.012,0.018);
	ALPHA = 0.62 * (1.0 - smoothstep(0.17,1.0,dot(d*d,d*d)));
}
"""
	var contact := ShaderMaterial.new()
	contact.shader = shader
	var patch := part(self,shadow,Vector3.UP*0.012,DARK)
	patch.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	patch.material_override = contact
	box(self,Vector3(0,0.68,0),Vector3(1.64,0.38,3.04),DARK)
	box(self,Vector3(0,1.04,0),Vector3(1.8,0.5,2.88),PAINT)
	box(self,Vector3(0,1.35,-0.5),Vector3(1.55,0.19,1.62),WHITE)
	box(self,Vector3(0,1.35,0.88),Vector3(1.46,0.15,0.9),DARK)
	for i in 7:
		box(self,Vector3(0,1.44,0.53+i*0.115),Vector3(1.35,0.04,0.038),METAL)
	box(self,Vector3(0,1.82,-0.8),Vector3(0.13,0.94,0.13),METAL)
	box(self,Vector3(0,2.28,-0.8),Vector3(0.76,0.32,0.35),WHITE)
	box(self,Vector3(0,2.26,-0.98),Vector3(0.7,0.25,0.06),DARK)
	box(self,Vector3(-0.67,1.96,1.14),Vector3(0.035,1.4,0.035),DARK)
	for s in [-1,1]:
		box(self,Vector3(s*0.6,1,1.455),Vector3(0.4,0.12,0.05),Color("ff321a"))
		box(self,Vector3(s*0.6,1,-1.455),Vector3(0.4,0.15,0.05),WHITE)
		box(self,Vector3(s*0.96,0.67,0),Vector3(0.18,0.18,2.5),METAL)
		for z in [-1.22,0.0,1.22]:
			box(self,Vector3(s*1.04,0.56,z),Vector3(0.4,0.14,0.19),DARK).rotation.z = -s*0.65
			var w := Node3D.new()
			add_child(w)
			w.position = Vector3(s*1.23,0.51,z)
			wheels.append(w)
			drum(w,Vector3.ZERO,0.47,0.4,DARK)
			drum(w,Vector3(s*0.21,0,0),0.29,0.08,METAL)
			drum(w,Vector3(s*0.26,0,0),0.15,0.08,PAINT)
			for i in 16:
				var a := TAU*i/16
				box(w,Vector3(0,cos(a),sin(a))*0.48,Vector3(0.44,0.063,0.095),Color("34383a")).rotation.x = a

func roll(distance: float) -> void:
	for w in wheels:
		w.rotate_x(-distance/0.51)
