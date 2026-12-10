"""Build the version-independent local Stream Deck plugin for Gravecord (Windows).
Run on CI, with Python 3 and npm available. No account token is needed.
"""
import json, os, subprocess, sys, zipfile, struct, zlib, math
from pathlib import Path
ROOT=Path(sys.argv[1]).resolve()
OUT=Path(sys.argv[2]).resolve()
P=ROOT/"com.jar.gravecord.sdPlugin"
P.mkdir(parents=True,exist_ok=True)
actions={
    "mute":("Toggle Mute","toggle_mute","muted",False,"MIC"),
    "deafen":("Toggle Deafen","toggle_deafen","deafened",False,"AUDIO"),
    "camera":("Toggle Camera","toggle_camera","camera",True,"CAM"),
    "disconnect":("Disconnect Voice","disconnect","",True,"LEAVE"),
}
def write(name,data):
    (P/name).write_text(data,encoding="utf-8")
manifest={"Name":"Gravecord","UUID":"com.jar.gravecord","Author":"Jar Remote Tools","Description":"Native local Gravecord voice controls","Version":"3.1.1.0","SDKVersion":2,"Software":{"MinimumVersion":"6.9"},"OS":[{"Platform":"windows","MinimumVersion":"10"}],"Nodejs":{"Version":"20"},"CodePath":"plugin.js","Icon":"icon","Category":"Gravecord","CategoryIcon":"icon","Actions":[]}
for key,(title,command,field,call,label) in actions.items():
    manifest["Actions"].append({"Name":title,"UUID":"com.jar.gravecord."+key,"Tooltip":title+" using the native local interface.","Icon":key,"DisableAutomaticStates":True,"Controllers":["Keypad"],"PropertyInspectorPath":"inspector.html","States":[{"Image":key+s,"TitleAlignment":"bottom","FontSize":11} for s in ("","-on","-offline")]})
write("manifest.json",json.dumps(manifest,indent=2))
write("package.json",json.dumps({"name":"gravecord-streamdeck","version":"3.1.1","private":True,"dependencies":{"faye-websocket":"0.11.4"}},indent=2))
write("plugin.js",r"""'use strict';
const net=require('node:net'),fs=require('node:fs'),path=require('node:path');
const Socket=require('faye-websocket').Client;
const actions={mute:{command:'toggle_mute',field:'muted'},deafen:{command:'toggle_deafen',field:'deafened'},camera:{command:'toggle_camera',field:'camera',call:true},disconnect:{command:'disconnect',call:true}};
const PIPE='\\\\.\\pipe\\gravecord-streamdeck-v1';
function request(command){return new Promise((resolve,reject)=>{
 let secret;try{secret=fs.readFileSync(path.join(process.env.LOCALAPPDATA,'gravecord','streamdeck-session-v1'),'utf8').trim();if(!/^[a-f0-9]{64}$/.test(secret))throw Error('Invalid session format');}catch(e){return reject(Error('Native session unavailable: '+(e.code||e.message)));}
 const body=Buffer.from(JSON.stringify({version:1,secret,command})),header=Buffer.alloc(4);header.writeUInt32LE(body.length);
 let buffer=Buffer.alloc(0),done=false;
 const sock=net.createConnection(PIPE);
 function finish(err,value){if(done)return;done=true;clearTimeout(timer);sock.destroy();err?reject(err):resolve(value);}
 const timer=setTimeout(()=>finish(Error('Native request timed out')),4200);
 sock.once('connect',()=>sock.write(Buffer.concat([header,body])));
 sock.on('data',chunk=>{buffer=Buffer.concat([buffer,chunk]);if(buffer.length<4)return;const n=buffer.readUInt32LE();if(!n||n>4096||buffer.length>4100)return finish(Error('Invalid response'));if(buffer.length<4+n)return;if(buffer.length!==4+n)return finish(Error('Invalid frame'));try{const r=JSON.parse(buffer.subarray(4));if(typeof r.ok!=='boolean'||typeof r.state?.ready!=='boolean')throw Error('Invalid state');finish(null,r);}catch(e){finish(e);}});
 sock.once('error',finish);sock.once('close',()=>finish(Error('Closed')));
});}
const arg=n=>process.argv[process.argv.indexOf('-'+n)+1];
const deck=new Socket('ws://127.0.0.1:'+arg('port')),keys=new Map(),panels=new Map(),pressed=new Set();
let state={},notice='',registered=false,pollPending=false,timer,queue=Promise.resolve();
function send(event,context,payload,action){if(registered&&deck.readyState===1)deck.send(JSON.stringify({event,context,payload,action}));}
function paint(c){const a=actions[keys.get(c)];if(!a)return;const available=state.ready&&(!a.call||(a.command==='disconnect'?state.in_call:state.connected));send('setState',c,{state:!available?2:a.field&&state[a.field]?1:0});}
function info(c){send('sendToPropertyInspector',c,{state,notice},'com.jar.gravecord.'+panels.get(c));}
function publish(){for(const c of keys.keys())paint(c);for(const c of panels.keys())info(c);}
function serial(fn){const p=queue.then(fn);queue=p.catch(()=>{});return p;}
async function native(command){try{let r;try{r=await request(command);}catch(error){if(command!=='status')throw error;await new Promise(resolve=>setTimeout(resolve,200));r=await request('status');}state=r.state;notice=r.error||'';publish();return r;}catch(e){state={};let diagnostic='';try{diagnostic=fs.readFileSync(path.join(process.env.LOCALAPPDATA,'gravecord','streamdeck-native-status.txt'),'utf8').trim().slice(0,180);}catch{}notice='Native connection failed: '+(e.code||e.message)+(diagnostic?' · '+diagnostic:' · Make sure the patched Gravecord is running.');publish();throw e;}}
function poll(){if(pollPending||(!keys.size&&!panels.size))return;pollPending=true;serial(()=>native('status')).catch(()=>{}).finally(()=>pollPending=false);}
function shutdown(){clearInterval(timer);process.exit(0);}
deck.onopen=()=>{deck.send(JSON.stringify({event:arg('registerEvent'),uuid:arg('pluginUUID')}));registered=true;timer=setInterval(poll,750);};deck.onclose=shutdown;deck.onerror=shutdown;process.on('SIGTERM',shutdown);
deck.onmessage=({data})=>{let m;try{m=JSON.parse(data);}catch{return;}const {event,action,context:c}=m;const a=action?.split('.').pop();if(!actions[a])return;switch(event){
case 'willAppear':keys.set(c,a);paint(c);poll();break;
case 'willDisappear':keys.delete(c);panels.delete(c);pressed.delete(c);break;
case 'propertyInspectorDidAppear':panels.set(c,a);info(c);poll();break;
case 'propertyInspectorDidDisappear':panels.delete(c);break;
case 'sendToPlugin':panels.set(c,a);info(c);poll();break;
case 'keyUp':pressed.delete(c);break;
case 'keyDown':if(pressed.has(c))return;pressed.add(c);serial(async()=>{try{const r=await native(actions[a].command);send(r.ok?'showOk':'showAlert',c);}catch{send('showAlert',c);}});break;
}};
""")
write("inspector.html",r"""<!doctype html><html><meta charset="utf-8"><style>
body{background:#252525;color:#ddd;font:13px system-ui;padding:12px}h3{color:#fff;margin:0 0 12px}button{padding:8px 12px;border:0;border-radius:6px;background:#5865f2;color:white;cursor:pointer}p{line-height:1.5}small{color:#aaa}
</style><h3>Gravecord · Native</h3><p id="status">Connecting…</p><p id="notice"></p><button id="repair">Get compatible update</button><p><small>No pairing or keyboard shortcuts.</small></p><script>
function connectElgatoStreamDeckSocket(port,uuid,registerEvent,info,actionInfo){const a=JSON.parse(actionInfo),ws=new WebSocket('ws://127.0.0.1:'+port),$=id=>document.getElementById(id);ws.onopen=()=>{ws.send(JSON.stringify({event:registerEvent,uuid}));ws.send(JSON.stringify({event:'sendToPlugin',action:a.action,context:a.context||uuid,payload:{command:'status'}}));};ws.onmessage=({data})=>{let m;try{m=JSON.parse(data);}catch{return;}if(m.event!=='sendToPropertyInspector')return;const s=m.payload.state||{};$('status').textContent=s.ready?'Connected'+(s.connected?' · In voice':''):'Native client unavailable';$('notice').textContent=m.payload.notice||'Native controls active.';};$('repair').onclick=()=>ws.send(JSON.stringify({event:'openUrl',payload:{url:'https://github.com/jarjarblue/gravecord/actions/workflows/gravecord-streamdeck.yml'}}));ws.onclose=()=>{$('status').textContent='Plugin disconnected';};}
</script></html>""")
# Draw original, simple high-contrast state icons. Standard library only.
def icon(name,size,mode):
    bg=(32,32,47,255); fg=(185,177,255,255) if mode==0 else (255,125,132,255) if mode==1 else (112,112,132,255)
    pixels=bytearray(bg*(size*size))
    def dot(x,y,r=2):
        for yy in range(max(0,int(y-r)),min(size,int(y+r+1))):
            for xx in range(max(0,int(x-r)),min(size,int(x+r+1))):
                if (xx-x)**2+(yy-y)**2<=r*r:
                    k=(yy*size+xx)*4;pixels[k:k+4]=bytes(fg)
    def line(x1,y1,x2,y2,w=3):
        x1,y1,x2,y2=[v*size/72 for v in (x1,y1,x2,y2)]
        n=max(1,int(math.hypot(x2-x1,y2-y1)*2))
        for i in range(n+1):dot(x1+(x2-x1)*i/n,y1+(y2-y1)*i/n,w*size/144)
    def poly(points,w=3):
        for a,b in zip(points,points[1:]):line(*a,*b,w)
    def arc(cx,cy,rx,ry,start,end,w=3):
        p=[(cx+rx*math.cos(math.radians(t)),cy+ry*math.sin(math.radians(t))) for t in range(start,end+1,3)];poly(p,w)
    if name in ("mute","icon"):
        poly([(30,21),(30,38),(33,42),(39,42),(42,38),(42,21),(39,17),(33,17),(30,21)])
        arc(36,35,13,15,0,180);line(23,35,23,32);line(49,35,49,32);line(36,50,36,58);line(28,58,44,58)
    elif name=="deafen":
        arc(36,36,19,19,180,360);poly([(17,36),(17,51),(26,51),(26,36),(17,36)]);poly([(55,36),(55,51),(46,51),(46,36),(55,36)])
    elif name=="camera":
        poly([(13,25),(43,25),(43,48),(13,48),(13,25)]);poly([(43,33),(57,25),(57,48),(43,40)])
    else:
        poly([(14,36),(22,29),(32,27),(40,27),(50,29),(58,36),(54,45),(44,43),(43,37),(29,37),(28,43),(18,45),(14,36)],4)
    if mode==1 and name!="disconnect":line(17,16,56,57,5)
    if mode==2:line(29,62,43,62,4)
    raw=b"".join(b"\0"+pixels[y*size*4:(y+1)*size*4] for y in range(size))
    def chunk(t,d):return struct.pack(">I",len(d))+t+d+struct.pack(">I",zlib.crc32(t+d)&0xffffffff)
    return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",size,size,8,6,0,0,0))+chunk(b"IDAT",zlib.compress(raw))+chunk(b"IEND",b"")
for name in ("icon",*actions):
    for mode,suffix in enumerate(("","-on","-offline")):
        if name=="icon" and mode:continue
        for size,scale in ((72,""),(144,"@2x")):
            (P/(name+suffix+scale+".png")).write_bytes(icon(name,size,mode))
assert (P / "package.json").is_file(), "Plugin package.json missing"
subprocess.run(["npm.cmd" if os.name=="nt" else "npm","install","--ignore-scripts","--no-audit","--no-fund","--omit=dev"],cwd=str(P),check=True)
subprocess.run(["node","--check",str(P/"plugin.js")],check=True)
OUT.parent.mkdir(parents=True,exist_ok=True)
with zipfile.ZipFile(OUT,"w",zipfile.ZIP_DEFLATED) as z:
    for f in sorted(P.rglob("*")):
        if f.is_file() and ".bin" not in f.parts:
            z.write(f,f.relative_to(ROOT).as_posix())
with zipfile.ZipFile(OUT) as z:
    assert z.testzip() is None
    assert P.name+"/manifest.json" in z.namelist()
print(OUT)
