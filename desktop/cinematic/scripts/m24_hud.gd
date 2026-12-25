extends Control

var host
var guide := false
const WHITE := Color("f6f5eb")
const ACCENT := Color("75e7ce")
const WARM := Color("ffb456")
const INK := Color("091419e0")

func word(pos: Vector2, value: String, px := 16, tint := WHITE) -> void:
	draw_string(ThemeDB.fallback_font,pos,value,HORIZONTAL_ALIGNMENT_LEFT,-1,px,tint)

func _draw() -> void:
	if not host: return
	if host.live and host.tick<0:
		word(Vector2(32,58),host.status+"    •    Esc   Sair",20,WARM)
		return
	var h := size.y
	var w := size.x
	var angle := posmod(roundi(-rad_to_deg(host.heading)),360)
	var delta: Vector3 = host.beacon.position-host.rover.position
	delta.y = 0
	var distance := delta.length()/9
	var failure: bool = host.status.contains("Sem tração")
	var color := WARM if failure else ACCENT
	draw_rect(Rect2(24,22,307,66),INK)
	draw_rect(Rect2(24,22,4,66),color)
	word(Vector2(43,47),"TRAVESSIA DO SAL    /    "+("DIRETO" if host.live else "REPRODUÇÃO"),13,color)
	word(Vector2(43,74),host.MODES[host.mode]+("    II" if host.paused else ""),21)
	draw_rect(Rect2(w-247,22,223,66),INK)
	word(Vector2(w-229,47),"TRAÇÃO   /   "+("FALHA" if failure else "NORMAL"),14,color)
	word(Vector2(w-229,74),"Destino    %.2f m" % distance,19)
	var center := Vector2(w/2,50)
	draw_rect(Rect2(center.x-105,22,210,47),INK)
	for i in range(-5,6):
		var x := center.x+i*17
		if abs(i)>1: draw_line(Vector2(x,40),Vector2(x,50),WHITE,1)
	word(center+Vector2(-22,2),"%03d°"%angle,17)
	if distance>0.15:
		var point: Vector3 = host.beacon.position-Vector3.UP*3.4
		if not host.camera.is_position_behind(point):
			var m: Vector2 = host.camera.unproject_position(point)
			draw_polyline(PackedVector2Array([m+Vector2.UP*13,m+Vector2.RIGHT*11,m+Vector2.DOWN*13,m+Vector2.LEFT*11,m+Vector2.UP*13]),ACCENT,3,true)
			draw_line(m+Vector2.DOWN*14,m+Vector2.DOWN*43,ACCENT,2)
	draw_rect(Rect2(24,h-126,228,86),INK)
	word(Vector2(40,h-73),"%.2f"%absf(host.velocity),38)
	word(Vector2(148,h-74),"m/s",18,ACCENT)
	draw_rect(Rect2(41,h-58,190,4),Color("526064"))
	draw_rect(Rect2(41,h-58,95*absf(host.velocity),4),color)
	draw_rect(Rect2(w-375,h-92,351,52),INK)
	word(Vector2(w-358,h-60),"H   Comandos      I   Telemetria      Esc   Sair",15)
	if not host.playback.is_empty():
		var length := w-680
		draw_rect(Rect2(275,h-92,length,52),INK)
		var event := ""
		for index in host.marks:
			if index<=host.tick: event=host.marks[index]
		word(Vector2(290,h-61),"%.1f s   ×%.1f    %s"%[host.cursor/10,host.speed,event],14)
		draw_rect(Rect2(275,h-43,length*host.cursor/maxi(1,host.playback.size()-1),3),color)
	if host.diagnostics or guide or host.tick<0 or host.incomplete:
		var lines: PackedStringArray = host.hud.text.split("\n")
		if guide:
			lines = host.help.text.split("\n")
		draw_rect(Rect2(24,106,w-48,lines.size()*26+22),INK)
		for j in lines.size(): word(Vector2(42,132+26*j),lines[j],15)
