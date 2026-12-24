'use strict';
const Session = (() => {
  const engine = typeof module === 'undefined' ? Play : require('./play.js');
  const LIMIT = 12000;
  const modes = {manual:'Manual', assist:'Assistido', auto:'Autónomo'};
  const plans = {salt:[[43,36],[62,58],[82,26]], dusk:[[33,22],[58,35],[78,75]]};
  const valid = condition => { if (!condition) throw new RangeError('Comando inválido'); };
  const initial = ({mission, environment, vehicle}) => {
    valid(['free','route'].includes(mission) && Object.hasOwn(plans,environment) && ['scout','cargo'].includes(vehicle));
    const route = mission === 'route' ? plans[environment].map(([x,y])=>({x,y})) : [];
    return {...engine.reset(),vehicle,environment,mission,route,target:route[0] || null,done:0,heading:0,travel:0};
  };
  function edit(state,key,value) {
    if (key === 'mode') {
      valid(Object.hasOwn(modes,value));
      return [{...state,mode:value},modes[value],'mode'];
    }
    if (key === 'wind') {
      valid(Number.isInteger(value) && value>=0 && value<=3);
      return [{...state,wind:value},'Vento · '+value,'info'];
    }
    if (key === 'fault') {
      valid(typeof value === 'boolean');
      return [{...state,fault:value},value?'Perda de tração':'Tração recuperada',value?'fault':'detection'];
    }
    let route = state.route;
    if (key==='undo') route=route.slice(0,-1);
    else {
      valid(['add','target'].includes(key) && [value.x,value.y].every(Number.isFinite));
      const point=engine.select(state,value).target;
      route=key==='add'?[...route,point]:[point,...route.slice(1)];
    }
    valid(route.length<=12);
    return [{...state,route,target:route[0] || null},key==='undo'?'Último ponto removido':key==='add'?'Ponto acrescentado':'Destino alterado','info'];
  }

  function create(config,adapter=engine) {
    const frames=[initial(config)];
    const parameters={...config};
    const events=[{t:0,label:'Partida',source:'controller',severity:'info'}];
    const inputs=[];
    const current=()=>frames.at(-1);
    function save(frame,label,severity,command) {
      if(frames.length>=LIMIT) return;
      const t=frames.length;
      frames.push(frame);
      if(command) inputs.push({t,...command});
      if(label) events.push({t,label,severity,source:['fault','detection'].includes(severity)?'fault':'controller'});
    }
    function send(key,value) {
      const [next,label,severity]=edit(current(),key,value);
      save(next,label,severity,{key,value});
    }
    function step(direction={x:0,y:0}) {
      if(frames.length>=LIMIT) return;
      valid([direction.x,direction.y].every(x=>Number.isFinite(x) && Math.abs(x)<=1));
      const prev=current();
      const next=adapter.step(prev,direction);
      const dx=next.x-prev.x,dy=next.y-prev.y;
      const reached=!next.fault && next.target && Math.hypot(next.x-next.target.x,next.y-next.target.y)<1.55;
      const route=reached?next.route.slice(1):next.route;
      const frame={...next,route,target:route[0] || null,done:next.done+Number(Boolean(reached)),
        heading:dx||dy?Math.atan2(dy*.62,dx):prev.heading,travel:prev.travel+Math.hypot(dx,dy)};
      const label=reached?(route.length?'Ponto '+frame.done+' atingido':'Chegada'):null;
      save(frame,label,'info',direction.x||direction.y?{key:'drive',value:direction}:null);
    }
    function record() {
      return {schema:'vv-explore.v1',origin:'illustrative',frames:[...frames],request:{parameters:{...parameters}},inputs:[...inputs],events:[...events],
        timebases:{session:frames.map((_,i)=>i)},channels:['x','y','wind','travel','done','fault','heading'].map(id=>({
          id,label:id,unit:'',kind:'metric',timebase:'session',values:frames.map(f=>Number(f[id]))}))};
    }
    return {get current(){return current()},get length(){return frames.length},get full(){return frames.length>=LIMIT},
      get eventCount(){return events.length},get events(){return events.slice()},at:i=>frames[i],step,send,record};
  }
  function open(data) {
    valid(data.schema==='vv-explore.v1' && data.origin==='illustrative');
    const {frames,events}=data;
    valid(Array.isArray(frames) && frames.length>0 && frames.length<=LIMIT);
    const start=initial(data.request.parameters);
    const inside=p=>p && [p.x,p.y].every(n=>Number.isFinite(n) && n>=4 && n<=96);
    for(const f of frames){
      valid(inside(f) && Array.isArray(f.route) && f.route.length<=12 && f.route.every(inside));
      valid(f.vehicle===start.vehicle && f.environment===start.environment && f.mission===start.mission);
      valid(typeof f.mode==='string' && Object.hasOwn(modes,f.mode) && typeof f.fault==='boolean');
      valid(Number.isInteger(f.wind) && f.wind>=0 && f.wind<=3 && Number.isFinite(f.heading));
      valid(Number.isInteger(f.done) && f.done>=0 && f.done<=LIMIT && Number.isFinite(f.travel) && f.travel>=0);
      valid(f.route.length ? f.target?.x===f.route[0].x && f.target?.y===f.route[0].y : f.target===null);
    }
    valid(Array.isArray(events) && events.length<=frames.length && events[0]?.t===0);
    events.forEach((e,i)=>{
      valid(Number.isInteger(e.t) && e.t<frames.length && (!i||events[i-1].t<e.t));
      valid(['mode','info','fault','detection'].includes(e.severity) && typeof e.label==='string' && e.label.length<=96);
    });
    return {length:frames.length,at:i=>frames[i],current:frames.at(-1),events,eventCount:events.length,readOnly:true};
  }
  return {create,open,modes};
})();
if(typeof module!=='undefined') module.exports=Session;
