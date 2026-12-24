const test = require('node:test');
const assert = require('node:assert/strict');
const Session = require('../../desktop/studio/ui/explore/session.js');
const config = {vehicle:'scout',environment:'salt',mission:'route'};
test('a falha interrompe a missão, a recuperação retoma o percurso',()=>{
 const s=Session.create(config);
 s.send('mode','auto'); s.step(); s.send('fault',true);
 const stop=s.current;
 s.step(); assert.equal(s.current.x,stop.x);
 s.send('fault',false);
 for(let i=0;i<600;i++) s.step();
 assert.equal(s.current.route.length,0);
 assert.equal(s.current.done,3);
 assert.equal(s.at(0).route.length,3);
 assert.ok(s.record().events.some(e=>e.severity==='fault'));
});
test('reprodução só lê amostras e mantém a ordem dos comandos',()=>{
 let calls=0;
 const s=Session.create({...config,mission:'free'},{step(){calls++;throw Error()}});
 s.send('add',{x:40,y:20});s.send('wind',2);s.send('undo');
 assert.equal(s.at(1).route.length,1);
 assert.equal(s.current.route.length,0);
 assert.equal(calls,0);
 assert.deepEqual(s.record().timebases.session,[0,1,2,3]);
});
test('recusa entradas inválidas',()=>{
 const s=Session.create(config);
 assert.throws(()=>s.send('mode','real'));
 assert.throws(()=>s.send('add',{x:NaN,y:20}));
 assert.throws(()=>s.send('wind',9));
});
test('abrir gravação mantém a falha e recusa dados adulterados',()=>{
 const s=Session.create(config);
 s.send('fault',true);s.step();s.send('fault',false);
 const data=JSON.parse(JSON.stringify(s.record()));
 const r=Session.open(data);
 assert.equal(r.at(2).fault,true);
 assert.equal(r.at(3).fault,false);
 assert.equal(r.step,undefined);
 assert.throws(()=>Session.open({...data,origin:'scientific'}));
 assert.throws(()=>Session.open({...data,events:[]}));
 assert.throws(()=>Session.open({...data,frames:[{x:Infinity}]}));
});
