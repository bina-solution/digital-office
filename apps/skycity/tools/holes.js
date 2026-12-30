// Where the sky is seen through the building (DGO-4657): run in the page's own console, or by a browser that a script drives, once SKY.ready.
// From 222 places inside, five ways round each, all but the building is taken away and the void is painted: whatever of it is still seen went
// out through a hole. The answer is where, in metres: `x,y,z,points`. Only the two open doors may be in it: z 23 (the entrance) and x 21-22, z 9-12.
// Each wall keeps the side it is seen from, since a wall that is there from one side only is a hole from the other.
(async()=>{
  const {THREE,gl,scene}=SKY, S=192, rt=new THREE.WebGLRenderTarget(S,S), cube=[[0,0,-1],[1,0,0],[0,0,1],[-1,0,0],[0,1,0]], px=new Uint8Array(S*S*4), M=SKY.mine(), G=M.ground;
  const H=SKY.hall(), hall=H.root, hid=[]; for(const o of scene.children) if(o!==hall&&o.visible&&!o.isLight&&!o.isLightProbeGrid){ hid.push(o); o.visible=false; }
  const flat=[0,1,2].map(side=>new THREE.MeshBasicMaterial({color:0x00ff00,side})), kept=[]; hall.traverse(o=>{ if(o.isMesh){ kept.push([o,o.material]); o.material=flat[(Array.isArray(o.material)?o.material[0]:o.material).side]; } });
  const bg=scene.background, fog=scene.fog; scene.background=new THREE.Color(1,0,1); scene.fog=null;
  const cam=new THREE.PerspectiveCamera(90,1,.05,600), hits=[], OUT={}; let seen=0;
  const Y=[1.6]; const pts=[]; for(let x=-34;x<=60;x+=4) for(let z=-19;z<=23;z+=4) { const g=G.at(x,z,0); if(g===0&&H.within(x,z)) pts.push([x,1.6,z]); const l=G.at(x,z,4.6); if(l!==null&&l>4) pts.push([x,l+1.6,z]); }
  const ray=new THREE.Raycaster();
  for(const p of pts) for(let k=0;k<5;k++){ cam.position.set(...p); cam.up.set(0,k===4?0:1,k===4?-1:0); cam.lookAt(p[0]+cube[k][0],p[1]+cube[k][1],p[2]+cube[k][2]); cam.updateMatrixWorld(); gl.setRenderTarget(rt); gl.clear(); gl.render(scene,cam); gl.readRenderTargetPixels(rt,0,0,S,S,px); seen++; let n=0,sx=0,sy=0; const list=[]; for(let i=0;i<S*S;i++) if(px[i*4]>200&&px[i*4+1]<60){ n++; if(list.length<4000) list.push(i); } if(n){ for(let q=0;q<list.length;q+=Math.max(1,Math.floor(list.length/80))){ const i=list[q],v=new THREE.Vector3((i%S+.5)/S*2-1,(Math.floor(i/S)+.5)/S*2-1,.5).unproject(cam).sub(cam.position).normalize(); let t=0,X,Y,Z; for(;t<120;t+=.1){ X=p[0]+v.x*t; Y=p[1]+v.y*t; Z=p[2]+v.z*t; if(!H.within(X,Z)||Y>11.6||Y<-5) break; } const key=[Math.round(X),Math.round(Y),Math.round(Z)].join(","); OUT[key]=(OUT[key]||0)+list.length/Math.min(80,list.length); } }
    if(0){ const dirs={}; hits.push([p.map(v=>+v.toFixed(1)),k,n,Object.entries(dirs).sort((a,b)=>b[1]-a[1]).slice(0,4).map(e=>e.join(":")).join(" ")]); } if(seen%40===0) await new Promise(r=>setTimeout(r,0)); }
  gl.setRenderTarget(null); for(const [o,m] of kept) o.material=m; scene.background=bg; scene.fog=fog; for(const o of hid) o.visible=true;
  return {views:seen,out:Object.entries(OUT).map(([k,n])=>[...k.split(",").map(Number),Math.round(n)]).filter(e=>e[3]>40).sort((a,b)=>b[3]-a[3]).slice(0,170).map(e=>e.join(",")).join(" ")};
})();
