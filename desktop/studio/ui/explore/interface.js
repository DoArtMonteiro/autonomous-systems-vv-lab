'use strict';
const $ = id => document.getElementById(id);
const map = $('terrain'), ctx = map.getContext('2d');
const modes = [...document.querySelectorAll('[data-mode]')];
const arrows = [...document.querySelectorAll('[data-direction]')];
const vectors = {up:[0,-1], down:[0,1], left:[-1,0], right:[1,0]};
const keys = {w:'up',s:'down',a:'left',d:'right',ArrowUp:'up',ArrowDown:'down',ArrowLeft:'left',ArrowRight:'right'};
const winds = ['Calmo','Fraco','Moderado','Forte'];
const held = new Set();
const config = () => ({vehicle:$('vehicle').value,environment:$('environment').value,mission:$('mission').value});
let session = Session.create(config());
let perspective=true;
let started=false, active=true, following=false, adding=false, playing=false;
let recordedEvents=[];
let cursor=null, eventCount=0, offset={x:0,y:0,k:1};
const canDrive = () => !session.readOnly && active && started && $('setup').hidden && cursor===null && !session.full;
const point = f => [f.x,f.y].map(Math.round).join(' / ');
function decision(s) {
  if(s.fault) return 'Tração interrompida. Desliga a falha para prosseguir.';
  if(s.mode==='assist') return 'O rover compensa o vento. A direção é tua.';
  if(s.mode==='manual') return 'Usa as setas. O vento desvia o rover em movimento.';
  if(!s.target) return s.done?'Percurso concluído. Rover parado.':'Marca o próximo destino.';
  return 'Rumo ao ponto '+(s.done+1)+' · '+point(s.target);
}

function paint(s,t) {
  if(perspective) return Vista.draw(ctx,s,following,t);
  const k=following?2:1;
  offset={k,x:Math.min(0,Math.max(1000*(1-k),500-s.x*10*k)),
    y:Math.min(0,Math.max(620*(1-k),310-s.y*6.2*k))};
  ctx.save();
  ctx.setTransform(k,0,0,k,offset.x,offset.y);
  drawTerrain(ctx,s,s.heading);
  ctx.lineWidth=2;
  ctx.strokeStyle='#e3f2a9';
  ctx.beginPath();
  for(let i=Math.max(0,t-600);i<=t;i++){
    const f=session.at(i);
    ctx.lineTo(f.x*10,f.y*6.2);
  }
  ctx.stroke();
  ctx.font='bold 15px Segoe UI';
  ctx.textAlign='center';
  let last=s;
  for(const [i,p] of s.route.entries()){
    const x=p.x*10,y=p.y*6.2;
    ctx.setLineDash([4,6]);
    ctx.strokeStyle='#fff3d4bb';
    ctx.beginPath();ctx.moveTo(last.x*10,last.y*6.2);ctx.lineTo(x,y);ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle=i?'#3c2b21':'#f9eaaf';
    ctx.beginPath();ctx.arc(x,y,13,0,Math.PI*2);ctx.fill();
    ctx.fillStyle=i?'#f9eaaf':'#3c2b21';
    ctx.fillText(String(s.done+i+1),x,y+5);
    last=p;
  }
  ctx.restore();
}

function timeline(t,s) {
  const replay=cursor!==null;
  $('live').textContent=replay?'Gravação':session.full?'Limite atingido':'● A gravar';
  $('seek').max=session.length-1;
  $('seek').value=t;
  $('time').value='T + '+t;
  $('play').textContent=playing?'Pausa':'Reproduzir';
  $('resume').disabled=session.readOnly || !replay || session.full;
  $('play').disabled=session.length<2;
  if(session.eventCount!==eventCount) recordedEvents=session.events;
  const events=recordedEvents;
  if(events.length!==eventCount){
    eventCount=events.length;
    if(events.length===1) $('events').replaceChildren();
    $('events').append(...events.slice($('events').children.length).map(e=>{
      const b=document.createElement('button');
      b.textContent=e.t+' · '+e.label;
      b.className=e.severity;
      b.onclick=()=>seek(e.t);
      return b;
    }));
  }
  const i=events.findLastIndex(e=>e.t<=t);
  const event=events[i], selected=$('events').children[i];
  if(!selected.hasAttribute('aria-current')){
    $('events').querySelector('[aria-current]')?.removeAttribute('aria-current');
    selected.setAttribute('aria-current','true');
    $('events').scrollLeft=selected.offsetLeft-30;
  }
  $('back').disabled=t===0;
  $('next').disabled=i===events.length-1;
  const at=session.at(event.t);
  const previous=session.at(Math.max(0,event.t-1));
  const recovery=events.find(e=>e.t>event.t && e.severity==='detection');
  $('analysis').textContent=event.label+' · T + '+event.t+' · '+point(at)+
    ' · Tração: '+(previous.fault?'interrompida':'ativa')+' → '+(at.fault?'interrompida':'ativa')+
    ' · Vento: '+winds[at.wind]+' · '+decision(at)+
    (at.fault?(recovery?' Recuperação registada em T + '+recovery.t+'.':' Sem recuperação registada.'):'')+
    ' Observação ilustrativa, sem avaliação científica.';
  const before=session.at(Math.max(0,event.t-1)),after=session.at(event.t);
  $('detail').textContent='T + '+event.t+' · '+event.label+' · '+point(after)+' · '+
    (before.mode===after.mode?Session.modes[after.mode]:Session.modes[before.mode]+' → '+Session.modes[after.mode])+' · '+decision(after);
}

function render(){
  const t=cursor??session.length-1,s=session.at(t), enabled=canDrive();
  $('coords').value=point(s);
  $('status').textContent=!started?'Pré-visualização':(s.fault?'Imobilizado':Session.modes[s.mode])+
    ' · '+s.done+(s.done===1?' ponto atingido · ':' pontos atingidos · ')+Math.round(s.travel)+' un.';
  $('lamp').dataset.fault=String(s.fault);
  $('guide').textContent=session.readOnly && s.fault?'Falha de tração registada. Avança para a recuperação.':decision(s);
  $('wind').value=s.wind;
  $('wind-label').value=winds[s.wind];
  $('wind').setAttribute('aria-valuetext',winds[s.wind]);
  $('fault').checked=s.fault;
  modes.forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.mode===s.mode)));
  for(const b of [...modes,$('wind'),$('fault'),$('append')]) b.disabled=!enabled;
  $('undo').disabled=!enabled||!s.route.length;
  $('append').setAttribute('aria-pressed',String(adding));
  $('camera').setAttribute('aria-pressed',String(following));
  arrows.forEach(b=>b.disabled=!enabled||s.fault||s.mode==='auto');
  map.dataset.dusk=!perspective && s.environment==='dusk';
  $('save').hidden=!started||!!session.readOnly;
  $('perspective').textContent=perspective?'Ver mapa':'Vista 3D';
  $('perspective').setAttribute('aria-pressed',String(perspective));
  document.querySelector('.map-title').textContent=s.environment==='salt'?'Planalto de Nacre':'Vale ao anoitecer';
  paint(s,t);
  if(started) timeline(t,s);
}
function send(key,value){
  if(!canDrive()) return;
  held.clear();
  session.send(key,value);
  render();
}
function seek(t,play=false){
  if(!started||!$('setup').hidden) return;
  held.clear();
  cursor=Math.min(session.length-1,Math.max(0,t));
  playing=play && cursor<session.length-1;
  render();
}
$('setup').onchange=()=>{if(!started){session=Session.create(config());render();}};
document.querySelector('#setup .primary').onclick=e=>{
  e.preventDefault();
  session=Session.create(config());
  $('native-check').textContent='';
  eventCount=0;
  cursor=null;
  following=adding=playing=false;
  started=true;
  $('notice').hidden=$('setup').hidden=true;
  $('tools').hidden=$('transport').hidden=$('restart').hidden=false;
  $('summary').textContent=['vehicle','mission'].map(id=>$(id).selectedOptions[0].text).join(' · ');
  map.focus({preventScroll:true});
  render();
};
$('inspect').onclick=()=>{
  $('analysis').hidden=!$('analysis').hidden;
  $('inspect').setAttribute('aria-expanded',String(!$('analysis').hidden));
  if(!$('analysis').hidden) $('analysis').scrollIntoView({block:'nearest'});
};
let revision=0;
window.addEventListener('message',e=>{
  if(e.source!==parent || !session.readOnly || e.data?.revision!==revision) return;
  if(e.data.checked===session.length) $('native-check').textContent='Rust · '+session.length+' posições lidas';
  else if(e.data.checked===false) $('native-check').textContent='Sem confirmação nativa';
});
$('perspective').onclick=()=>{perspective=!perspective;render();};
$('save').onclick=()=>{
  const blob=new Blob([JSON.stringify(session.record())],{type:'application/json'});
  const link=document.createElement('a');
  link.href=URL.createObjectURL(blob);
  link.download='travessia.vv-explore.json';
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),3000);
};
$('load').onclick=()=>$('file').click();
$('file').onchange=async e=>{
  const file=e.target.files[0];
  e.target.value='';
  if(!file) return;
  try {
    if(file.size>24*1024*1024) throw Error();
    const recorded=Session.open(JSON.parse(await file.text()));
    session=recorded;
    $('native-check').textContent='';
    if(window!==parent){
      const samples=Array.from({length:session.length},(_,i)=>{
        const {x,y}=session.at(i);
        return [Math.round(x*1000),Math.round(y*1000)];
      });
      parent.postMessage({kind:'explore-recorded',revision:++revision,samples},'*');
    }
    held.clear(); playing=adding=following=false;
    started=true; cursor=eventCount=0;
    $('events').replaceChildren();
    $('setup').hidden=$('notice').hidden=true;
    $('tools').hidden=$('transport').hidden=$('restart').hidden=false;
    $('summary').textContent='Gravação ilustrativa · Apenas leitura';
    render();
  } catch {
    $('notice').hidden=false;
    $('notice').textContent='Gravação inválida ou superior a 24 MiB. A sessão foi preservada.';
  }
};
$('restart').hidden=true;
$('restart').onclick=()=>{
  held.clear(); playing=false;
  $('cancel').hidden=$('setup').hidden=false;
  $('restart').hidden=true;
  $('transport').hidden=true;
  render();
};
$('cancel').onclick=()=>{$('transport').hidden=false;$('setup').hidden=true;$('restart').hidden=false;render();};
$('undo').onclick=()=>send('undo');
$('append').onclick=()=>{adding=!adding;render();};
$('camera').onclick=()=>{following=!following;render();};
function mark(p){
  if(adding && session.current.route.length>=12){$('guide').textContent='Limite de 12 pontos. Remove o último antes de acrescentar outro.';return;}
  send(adding?'add':'target',p);
}
map.onclick=e=>{
  const r=map.getBoundingClientRect();
  if(perspective){
    const p=Vista.ground((e.clientX-r.left)*1000/r.width,(e.clientY-r.top)*620/r.height);
    if(p) mark(p);
    else $('guide').textContent='Escolhe um ponto no solo ou muda para o mapa.';
    return;
  }
  mark({x:((e.clientX-r.left)*1000/r.width-offset.x)/offset.k/10,
    y:((e.clientY-r.top)*620/r.height-offset.y)/offset.k/6.2});
};
map.onkeydown=e=>{if(e.key==='Enter') mark({x:71,y:50});};
modes.forEach(b=>b.onclick=()=>{send('mode',b.dataset.mode);map.focus({preventScroll:true});});
$('wind').oninput=e=>send('wind',Number(e.target.value));
$('fault').onchange=e=>send('fault',e.target.checked);
$('seek').oninput=e=>seek(Number(e.target.value));
$('back').onclick=()=>seek(session.events.findLast(e=>e.t<(cursor??session.length-1))?.t??0);
$('next').onclick=()=>seek(session.events.find(e=>e.t>cursor)?.t??session.length-1);
$('play').onclick=()=>seek(cursor===null||cursor===session.length-1?0:cursor,!playing);
$('resume').onclick=()=>{if(session.readOnly)return;cursor=null;playing=false;render();};
arrows.forEach(b=>b.onclick=()=>{
  if(!canDrive()) return;
  const [x,y]=vectors[b.dataset.direction];
  session.step({x,y});render();
});
$('wind').onpointerup=()=>map.focus({preventScroll:true});
$('wind').onkeyup=e=>{if(['End','Home','Enter','Escape'].includes(e.key))map.focus({preventScroll:true});};
window.onkeydown=e=>{
  if(e.ctrlKey||e.altKey||e.metaKey)return;
  if(session.current.fault||!keys[e.key]||!canDrive()||(e.target.matches('input,select') && !(e.target===$('wind') && /^[wasd]$/.test(e.key)))||session.current.mode==='auto') return;
  e.preventDefault();
  held.add(keys[e.key]);
};
window.onkeyup=e=>held.delete(keys[e.key]);
window.onblur=()=>held.clear();
document.onvisibilitychange=()=>held.clear();
window.onmessage=e=>{
  if(e.source!==parent || typeof e.data?.exploreActive!=='boolean') return;
  active=e.data.exploreActive;
  held.clear();render();
};
setInterval(()=>{
  if(!active||document.hidden) return;
  if(playing) return seek(cursor+Number($('speed').value),true);
  if(!canDrive()) return;
  let x=0,y=0;
  for(const key of held){x+=vectors[key][0];y+=vectors[key][1];}
  session.step({x,y});render();
},45);
render();
