'use strict';
// Coordenadas locais da câmara. O plano do solo tem uma inversa para editar o percurso.
const Vista = (() => {
  const {sin,cos,PI}=Math;
  const horizon=191;
  let camera;
  function ground(x,y){
    if(y<=horizon || !camera) return null;
    const d=7200/(y-horizon)-camera.distance, r=(x-500)*(d+camera.distance)/780;
    return {x:camera.x+d*camera.a-r*camera.b,y:camera.y+d*camera.b+r*camera.a};
  }
  function draw(c,s,close,t){
    const dusk=s.environment==='dusk';
    const yaw=close?Math.atan2(sin(s.heading)/.62,cos(s.heading))-.24:-.75;
    const a=cos(yaw),b=sin(yaw),distance=close?21:30;
    camera={x:s.x,y:s.y,a,b,distance};
    function project(x,y,z=0){
      const u=x-s.x,v=y-s.y,depth=distance+u*a+v*b;
      if(depth<5)return null;
      return [500+780*(v*a-u*b)/depth,horizon+(7200-z*780)/depth,depth];
    }
    function poly(points,color){
      if(points.some(p=>!p))return;
      c.beginPath();
      for(const p of points)c.lineTo(p[0],p[1]);
      c.closePath();c.fillStyle=color;c.fill();
    }
    function circle(x,y,r,color){
      c.fillStyle=color;c.beginPath();c.arc(x,y,r,0,2*PI);c.fill();
    }
    const sky=c.createLinearGradient(0,0,0,210);
    sky.addColorStop(0,dusk?'#232143':'#427d93');
    sky.addColorStop(.8,dusk?'#e78777':'#f9d59a');
    sky.addColorStop(1,'#ffdea6');c.fillStyle=sky;c.fillRect(0,0,1000,220);
    circle(757,107,48,'#ffefbb');
    for(let i=0;i<4;i++){
      const pts=[[0,223]];
      for(let x=0;x<=1000;x+=4){
        const u=x+170*yaw+i*129;
        const h=172+10*i-38*Math.abs(sin(u*.008))-31*Math.max(0,Math.min(1,4*sin(u*.023)))+3*sin(u*.21);
        pts.push([x,h]);
      }
      poly([...pts,[1000,223]],(dusk?['#cb7976','#a85e69','#784957','#51364e']:['#e7af88','#cb8766','#ab6446','#804333'])[i]);
    }
    const soil=c.createLinearGradient(0,200,0,620);
    soil.addColorStop(0,dusk?'#dc9d8e':'#f9dbae');
    soil.addColorStop(1,dusk?'#554460':'#c88759');
    c.fillStyle=soil;c.fillRect(0,204,1000,416);
    // Fissuras e manchas de sal fixas no mundo.
    for(let i=0;i<1800;i++){
      const x=(i*67.13%182)-41,y=(i*31.73%179)-40+sin(i)*3;
      const p=project(x,y);
      if(!p||p[0]<-50||p[0]>1050||p[1]>660)continue;
      const r=130/p[2]*(1+.6*sin(i));
      poly([[p[0]-r,p[1]],[p[0]+r*2,p[1]-r*.2],[p[0]+r,p[1]+r*.25]],i%3?'#fff5dc55':'#42263844');
    }
    const faces=[];
    function face(vertices,color){
      const points=vertices.map(v=>project(...v));
      if(points.every(Boolean))faces.push({points,color,d:points.reduce((n,p)=>n+p[2],0)/points.length});
    }
    function box(x,y,z,l,w,h,yaw,colors){
      const corner=(u,v,k)=>[x+u*cos(yaw)-v*sin(yaw),y+u*sin(yaw)+v*cos(yaw),z+k];
      const bottom=[corner(-l,-w,0),corner(l,-w,0),corner(l,w,0),corner(-l,w,0)];
      const top=bottom.map(([x,y,z])=>[x,y,z+h]);
      for(let j=0;j<4;j++){
        const k=(j+1)%4;
        face([bottom[j],bottom[k],top[k],top[j]],colors[j%2]);
      }
      face(top,colors[2]);
    }
    for(let i=0;i<64;i++){
      const x=(i*41.51%126)-13,y=(i*19.61%130)-15;
      const p=project(x,y);
      if(!p||p[2]<distance+7)continue;
      const size=.5+Math.pow(sin(33*i),6)*3;
      const rim=(j,r,z)=>[x+size*r*cos(i+j*PI/3),y+size*r*.72*sin(i+j*PI/3),z*size];
      const top=[];
      for(let j=0;j<6;j++){
        const peak=k=>rim(k,.58,.51+.13*cos(i+k*PI/3));
        top.push(peak(j));
        face([rim(j,1,0),rim(j+1,1,0),peak(j+1),peak(j)],['#99553e','#773f31','#b56e48'][j%3]);
      }
      face(top,'#de9d6a');
    }
    const route=[s,...s.route];
    c.strokeStyle='#fffbda';c.lineWidth=3;c.setLineDash([9,7]);c.beginPath();
    for(const v of route){const p=project(v.x,v.y);if(p)c.lineTo(p[0],p[1]);}
    c.stroke();c.setLineDash([]);
    const angle=Math.atan2(sin(s.heading)/.62,cos(s.heading));
    const local=(u,v)=>[s.x+u*cos(angle)-v*sin(angle),s.y+u*sin(angle)+v*cos(angle)];
    const body=(u,v,z,l,w,h,palette)=>box(...local(u,v),z,l,w,h,angle,palette);
    const metal=['#ded2af','#bba785','#fff3d4'],dark=['#252e36','#1a2129','#46545a'];
    const orange=['#d34b22','#982d17','#ff8339'];
    poly(Array.from({length:28},(_,i)=>project(...local(3.7*cos(i*PI/14)-.5,2.5*sin(i*PI/14)+.65))), '#34203055');
    body(0,0,.62,2.2,1.3,.57,dark);
    body(0,0,1.19,2.3,1.44,.68,metal);
    body(-2.31,0,1.3,.04,1.38,.29,s.fault?['red','red','red']:orange);
    body(.55,0,1.87,1.33,1.23,.56,metal);
    body(.65,0,2.44,1,.98,.08,dark);
    for(let i=-2;i<=2;i++)body(.65+i*.37,0,2.53,.014,.96,.01,metal);
    body(-1.3,0,1.88,.75,1.18,s.vehicle==='cargo'?1.25:.32,orange);
    body(1.47,0,2.5,.09,.09,1.05,dark);
    body(1.47,0,3.55,.3,.56,.4,metal);
    body(1.47,0,3.95,.19,.19,.14,s.fault?['red','red','red']:orange);
    for(const u of [-1.83,0,1.83])for(const side of [-1,1]){
      const ring=(i,v,r)=>{const theta=i*PI/8-s.travel/.83;return [...local(u+r*cos(theta),side*v),.84+r*sin(theta)];};
      for(let i=0;i<16;i++){
        face([ring(i,1.35,.83),ring(i+1,1.35,.83),ring(i+1,2.04,.83),ring(i,2.04,.83)],i%2?'#313033':'#171e24');
        face([ring(i,2.04,.83),ring(i+1,2.04,.83),ring(i+1,2.04,.4),ring(i,2.04,.4)],'#22222a');
        face([ring(i,2.05,.4),ring(i+1,2.05,.4),ring(i,2.05,0)],i%4?'#b9ac92':'#514843');
      }
    }
    faces.sort((f,g)=>g.d-f.d).forEach(f=>poly(f.points,f.color));
    s.route.forEach((v,i)=>{
      const p=project(v.x,v.y);
      if(!p||p[1]>600)return;
      c.fillStyle='#ffef9d';c.fillRect(p[0],p[1]-55,2,55);
      circle(p[0],p[1]-55,15,i?'#26303b':'#ffa545');
      c.fillStyle=i?'white':'#33251e';c.font='bold 16px Segoe UI';c.textAlign='center';
      c.fillText(String(s.done+i+1),p[0],p[1]-49);
    });
    if(s.wind){
      c.fillStyle='#fff3d455';
      for(let i=0;i<38;i++)c.fillRect((61*i+t*s.wind*6)%1050-50,230+i*53%370,12*s.wind,1);
    }
  }
  return {draw,ground};
})();
