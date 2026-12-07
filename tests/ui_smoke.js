const fs=require("fs"),vm=require("vm");
const port=process.argv[2],html=fs.readFileSync("web/index.html","utf8"),js=html.match(/<script>([\s\S]*)<\/script>/)[1];
const realFetch=fetch,cache={},errs=[],log=[];
const ctx2d=new Proxy({},{get:(t,k)=>k in t?t[k]:()=>{} ,set:(t,k,v)=>{t[k]=v;return true}});
function el(){return{innerHTML:"",value:"",checked:false,style:{},dataset:{},clientWidth:800,clientHeight:520,width:0,height:0,classList:{toggle(){},add(){},remove(){}},
 appendChild(){},setAttribute(){},focus(){}, insertAdjacentHTML(p,h){this.innerHTML+=h},scrollIntoView(){},querySelector(){return el()},querySelectorAll(){return[]},addEventListener(){},closest(){return null},
 getContext(){return ctx2d},toBlob(cb){cb(null)},captureStream(){return{}},click(){},remove(){},showModal(){},close(){},getBoundingClientRect(){return{left:0,top:0,width:800,height:520}}}}
const get=k=>cache[k]||(cache[k]=el());
const sandbox={document:{querySelector:get,getElementById:i=>get("#"+i),querySelectorAll:()=>[],addEventListener(){},createElement:()=>el()},
 localStorage:{getItem:()=>null,setItem(){}},window:{open(u){log.push("open "+u)},location:{}},alert:m=>log.push("alert: "+String(m).slice(0,80)),confirm:()=>true,
 setInterval:()=>0,clearInterval(){},setTimeout,clearTimeout,fetch:(u,o)=>realFetch("http://127.0.0.1:"+port+u,o),performance,requestAnimationFrame:f=>setTimeout(f,0),URL,Blob,console,encodeURIComponent,JSON,Math,Date,Promise};
sandbox.window=sandbox;sandbox.window.open=u=>log.push('open '+u);vm.createContext(sandbox);vm.runInContext(js,sandbox);
const run=code=>vm.runInContext(code,sandbox);
const main=()=>get("#main").innerHTML;
async function paso(nombre,codigo,checks=[],cual="#main"){try{await run(codigo);const h=get(cual).innerHTML;
  for(const m of ["undefined","[object","NaN"]) if(h.includes(m)) errs.push(`${nombre}: aparece «${m}» en el HTML`);
  for(const c of checks) if(!h.includes(c)) errs.push(`${nombre}: falta «${c}»`);console.log("ok  ",nombre,h.length)}catch(e){errs.push(`${nombre}: ${e.message}`);console.log("FALLO",nombre,e.message)}}
(async()=>{
 await new Promise(r=>setTimeout(r,800));
 const B=+process.argv[3],CART=+process.argv[4],VID=+process.argv[5];
 await paso("oficina","view='oficina';oficina()",["Coordinador"]);await paso("oficina (agentes)","view='oficina';oficina()",["go('agente','publicidad')","go('agente','contratos')","Resumen del Analista"],"#of_dyn");
 for(const k of ["coordinador","buscador","publicidad","video","imagenes","webs","comercial","contratos","automatizaciones"]) await paso("agente "+k,`view='agente';cur='${k}';agente()`,["Habla con","Tus instrucciones"].concat(k==="buscador"?[]:[]));
 await paso("fuentes del buscador","fuentesCard()",["Fuentes de negocios"],"#fuentesCard");
 await paso("Overture","ovCard()",["Overture Places","Aún no importado"],"#ovCard");
 await paso("radar","view='radar';cur=null;radar()",["Barrio o zona","Mi lista","optgroup","Overture","OpenStreetMap","Marcar punto en el mapa","500 m"]);
 if(/Censo Diputació|Censo del Ajuntament|Foursquare \(de pago\)/.test(main())) errs.push("Radar muestra fuentes retiradas");
 await paso("radio","RD.marcando=true;elegirPunto(41.416,2.176)",["Quitar punto","distancia al punto"]);
 if(get("#r_buscar").textContent!=="Buscar alrededor") errs.push("No aparece el modo de búsqueda circular");
 run("RD.centro=null;radarDraw()");
 await paso("ficha provisional Foursquare","RD.sel={name:'Pelu FSQ',osm_ref:'fsq/f1',fuente:'Foursquare',restringida:true,solo_vivo:true,address:'',phone:'+34 93',email:'',web_url:'',web_status:'sin_comprobar',web_nota:'x',neighborhood:'',sources:{name:{fuente:'Foursquare',url:'https://foursquare.com',fecha:'2026-12-06'}}};view='previa';previa()",["no permite guardar sus datos","mn_n","Guardar con los datos que he escrito"]);
 await paso("ficha provisional normal","RD.sel={name:'Pelu OSM',osm_ref:'node/1',fuente:'OpenStreetMap',address:'',phone:'',email:'',web_url:'',web_status:'sin_comprobar',web_nota:'x',neighborhood:'',sources:{name:{fuente:'OpenStreetMap',url:'https://www.openstreetmap.org/node/1',fecha:'2026-12-06'}}};previa()",["Añadir al CRM y abrir su ficha"]);await paso("radar lista vacía","radarLista()",["Elige zona"],"#cnt");
 await paso("negocios","view='negocios';negocios()",["Pelu Marta"],"#tb");
 await paso("ficha",`view='ficha';cur=${B};ficha()`,["Pídele algo al Coordinador","Publicidad y vídeo","Asistente de atención"]);
 await paso("publicidad lista",`pub()`,["Crear cartel","Crear vídeo"],"#pub");
 await paso("cartel editor",`pubAbrir(${CART})`,["Aplicar cambios","Descargar SVG","Descargar PNG"],"#pubEd");
 await paso("ideas de titulares",`pcIdeas()`,["Pulsa para usar"],"#pc_ideas");
 await paso("video editor",`pubAbrir(${VID})`,["Escena 1","Grabar y descargar","Vista previa"],"#pubEd");
 await paso("chat enviar",`chatSend('coordinador','dame un resumen',${B})`,["Negocios:"],"#ch_coordinador");
 await paso("chat opciones",`chatSend('coordinador','busca peluquerías',null)`,["¿En qué barrio?","data-o"],"#ch_coordinador");
 await paso("chat enlace",`chatSend('coordinador','haz un cartel de Pelu Marta',null)`,["Cartel creado","data-e"],"#ch_coordinador");
 await paso("aprendizajes","view='aprendizajes';aprendizajes()",["Por revisar"]);
 await paso("conexiones","view='conexiones';conexiones()",["IAs (opcional)","Google Calendar","WhatsApp"]);
 await paso("pruebas","view='pruebas';pruebas()",["Provocar fallos"]);
 // dibujo del vídeo con un lienzo simulado
 try{run(`pintarVideo(ctx2d_,[{},{}],[{duracion:3,efecto:'zoom'},{duracion:3,efecto:'fade'}],3200,100,100)`)}catch(e){ if(!/ctx2d_/.test(e.message)) errs.push("pintarVideo: "+e.message)}
 sandbox.ctx2d_=ctx2d;try{run(`pintarVideo(ctx2d_,[{},{}],[{duracion:3,efecto:'zoom'},{duracion:3,efecto:'fade'}],3200,100,100);pintarVideo(ctx2d_,[{},{}],[{duracion:3,efecto:'zoom'},{duracion:3,efecto:'fade'}],100,100,100)`);console.log("ok   pintarVideo")}catch(e){errs.push("pintarVideo: "+e.message)}
 console.log("\nERRORES:",errs.length?errs:"ninguno");console.log("avisos/aperturas:",log.slice(0,6));process.exit(errs.length?1:0)})();
