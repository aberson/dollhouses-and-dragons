(function(){
"use strict";
var s, sessionNo=3, ideaAt=0, sugAt=0;
var SUGS=[
  {q:"The bridge wobbles! What do you do?",c:["Hold hands","Crawl across","Ask the snail for help"]},
  {q:"Bramble asks his riddle. Who answers?",c:["I do!","We whisper together","Ask for a hint"]},
  {q:"Something giggles under the bridge. What now?",c:["Peek under","Giggle back","Tiptoe away"]}
];
function sug(){return SUGS[sugAt%SUGS.length];}
var IDEAS=[
  {kind:"buttons",label:"Buttons idea",title:"The goblin has your sock! What now?",detail:"Grumble waves the sock and dances.",choices:["Tickle him","Offer a trade","Sing a song"]},
  {kind:"scene",label:"Scene idea",title:"The Glow-worm Cave",detail:"A cave lit by friendly glow-worms that hum little tunes."},
  {kind:"enemy",label:"Silly enemy idea",title:"Grumble the Sock Goblin",detail:"Steals left socks and giggles when tickled."},
  {kind:"activity",label:"Activity idea",title:"Follow the humming",detail:"The glow-worms hum louder near the hidden door."}
];
function fresh(){
  s={screen:"home",opts:false,shared:false,
     paired:{A:false,B:false,T:false},codes:{A:"4104",B:"7352",T:"6618"},
     avatar:{A:"kept",B:"kept"},avSec:0,
     pics:[{id:1,title:"The Jellybean Bridge",state:"ok"},{id:2,title:"The Glow-worm Cave",state:"ok"}],
     shownId:1,newPic:"",
     scene:"The Jellybean Bridge",activity:"Answer the snail's riddle",draft:{scene:null,activity:null,from:null},
     cast:["Bramble the Snail (friend)"],enemy:false,
     tray:[],making:null,
     buttons:null,pending:null,last:null,
     comp:{q:"What do you do?",c:["","","",""],forSeat:"auto",ideaId:null},
     recent:[{q:"How do you cross the bridge?",c:["Tiptoe across","Bounce across","Ask the snail"]}],
     turn:null,history:[],mic:"on",pace:"Normal",picPace:"ask",steer:"",steerShown:"",tool:"story",pop:null,dev:null,devCode:null,nid:10};
}
fresh();
function esc(t){return String(t).replace(/[&<>"]/g,function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c];});}
function say(t){document.getElementById("say").textContent=t;}
function nm(x){return x==="A"?"Pip":x==="B"?"Luna":x==="E"?"Grumble":"the tablet";}
function av(seat,size){var n=seat==="A"?"P":seat==="B"?"L":"G";return '<span class="av '+seat+'" style="width:'+size+'px;height:'+size+'px;font-size:'+Math.round(size*0.45)+'px">'+n+'</span>';}
function keyFor(t){t=String(t).toLowerCase();return t.indexOf("cave")>=0?"cave":(t.indexOf("castle")>=0||t.indexOf("fort")>=0)?"castle":t.indexOf("bridge")>=0?"bridge":"other";}
function pic(title,w,h,label){var k=title===null?"none":keyFor(title);return '<div class="pic '+k+'" style="width:'+w+';height:'+h+'px">'+esc(label===undefined?(title===null?"no picture yet":title):label)+'</div>';}
function fmt(n){return Math.floor(n/60)+":"+("0"+(n%60)).slice(-2);}
function seats(){return s.shared?["T"]:["A","B"];}
function shown(){for(var i=0;i<s.pics.length;i++) if(s.pics[i].id===s.shownId) return s.pics[i];return null;}
function okPics(){return s.pics.filter(function(p){return p.state==="ok";});}
function curTurn(){return s.turn?s.turn.order[s.turn.i]:null;}
function turnChild(){var c=curTurn();return (c==="A"||c==="B")?c:null;}
function effFor(){return s.comp.forSeat==="auto"?(turnChild()||"all"):s.comp.forSeat;}
function nPicks(){return s.buttons?Object.keys(s.buttons.picks).length:0;}
function pickers(){return Object.keys(s.buttons.picks).map(function(k){return k==="T"?"The tablet":nm(k);});}
function waiting(){return s.tray.length+(s.making?1:0);}
function find(id){for(var i=0;i<s.tray.length;i++) if(String(s.tray[i].id)===String(id)) return i;return -1;}
function advance(){s.turn.i=(s.turn.i+1)%s.turn.order.length;if(s.turn.i===0) s.turn.round++;}

/* ---------- top bar ---------- */
function top(){
  var steps=[["home","Home"],["ready","Get ready"],["play","Play"],["wrap","Wrap up"]];
  var h='<div class="m-top"><span class="brand">Dollhouses and Dragons</span><span class="sess">Moonberry Woods'+(s.screen==="home"?"":" · Session "+sessionNo)+'</span><span class="steps">';
  steps.forEach(function(x,i){h+='<span class="'+(s.screen===x[0]?"on":"")+'">'+x[1]+'</span>'+(i<3?'<i>›</i>':'');});
  h+='</span><span class="right">';
  if(s.screen==="ready"||s.screen==="play"){
    h+='<button class="chip '+(s.mic==="on"?"ok":"off")+'" data-act="mic" title="Tap to pause or resume"><span class="dot"></span>'+(s.mic==="on"?"Listening · 4 s ago":"Microphone paused")+'</button>';
    if(s.shared) h+='<button class="chip '+(s.paired.T?"ok":"")+'" data-act="dev" data-v="T"><span class="dot"></span>Shared tablet</button>';
    else ["A","B"].forEach(function(x){h+='<button class="chip '+(s.paired[x]?"ok":"")+'" data-act="dev" data-v="'+x+'" title="This child\'s tablet and character"><span class="dot"></span>'+av(x,18)+nm(x)+'</button>';});
  }
  if(s.screen==="play") h+='<button class="chip '+(waiting()?"hot":"")+'" data-act="noopw">'+waiting()+' waiting</button>';
  h+='<button class="chip" data-act="noop" data-v="Settings holds the exact pace in seconds, which AI tool writes ideas, and the PIN. It opens over the page and applies at once, with no Save button.">Settings</button>';
  if(s.screen==="play") h+='<button class="chip end" data-act="endask">End session</button>';
  return h+'</span></div>';
}
function pops(){
  if(s.pop==="end") return '<div class="pop"><b>End Session '+sessionNo+'?</b><p style="margin:6px 0">The children\'s screens clear and go back to the code screen, and the story is saved. This cannot be undone.</p><div class="row"><button class="btn sm pri" data-act="popclose">Keep playing</button><button class="btn sm" data-act="end">End the session</button></div></div>';
  if(s.pop==="dev"){
    var seat=s.dev,p=s.paired[seat],who=seat==="T"?"The shared tablet":((seat==="A"?"Child A":"Child B")+" · "+(seat==="A"?"Pip the Brave Mouse":"Luna Sparklehoof"));
    var h='<div class="pop"><div class="row">'+(seat==="T"?"":av(seat,34))+'<div style="flex:1"><b>'+who+'</b><br><span style="font-size:13.5px;color:var(--soft)">'+(p?"Tablet connected, last seen 2 s ago.":"No tablet connected.")+'</span></div>';
    if(s.devCode===seat) h+='<div style="text-align:right"><div style="font-size:12.5px;color:var(--soft)">Type on the tablet</div><div class="code" style="font-size:24px">'+s.codes[seat]+'</div></div>';
    h+='</div><div class="acts" style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px"><button class="btn sm" data-act="devcode">New code (tablet closed or swapped)</button>';
    if(seat!=="T") h+='<button class="btn sm" data-act="noop" data-v="Rename opens the name in place. It keeps the character and its picture, and the tablet follows within a second. Not wired in the mock-up.">Rename character</button><button class="btn sm" data-act="noop" data-v="A new character picture is made and waits in the tray, labelled as an avatar, with its own Looks good and Try again. Not wired in the mock-up.">New character picture</button>';
    return h+'<button class="btn sm ghost" data-act="popclose">Close</button></div></div>';
  }
  return "";
}

/* ---------- home ---------- */
function home(){
  var h='<div class="box homecard"><div><h4>Moonberry Woods · last time (Session '+(sessionNo-1)+')</h4>'+
  '<p style="margin-top:0">The heroes crossed the Jellybean Bridge, answered Bramble the Snail\'s riddle and got a sock back from Grumble the Sock Goblin by tickling him. Queen Marmalade invited them to the Pillow Fort Castle for next time.</p>'+
  '<div class="row" style="margin:10px 0">'+av("A",44)+'<span><b>Pip the Brave Mouse</b><br><span style="color:var(--soft);font-size:13.5px">Child A</span></span>&nbsp;&nbsp;'+av("B",44)+'<span><b>Luna Sparklehoof</b><br><span style="color:var(--soft);font-size:13.5px">Child B</span></span></div>'+
  '<button class="btn pri big" data-act="same">Start Session '+sessionNo+' with the same players</button> <button class="btn ghost" data-act="opts">'+(s.opts?"Hide options":"Change options")+'</button>';
  if(s.opts){h+='<div class="box" style="margin-top:10px;background:#faf7ff"><div class="kv">'+
    '<span class="k">Screens</span><span class="seg"><button data-act="shared" data-v="0" class="'+(s.shared?"":"on")+'">One per child</button><button data-act="shared" data-v="1" class="'+(s.shared?"on":"")+'">One shared screen</button></span><span></span>'+
    '<span class="k">Adventure</span><span>a castle · a friendly dragon · gentle</span><button class="btn sm" data-act="noop" data-v="Opens the three adventure fields (place, who lives there, how tricky), filled with last time\'s values. Not wired in the mock-up.">Edit</button>'+
    '<span class="k">Microphone</span><span>Listen to the room: on</span><button class="btn sm" data-act="noop" data-v="Turns listening off for this session. Not wired in the mock-up.">Turn off</button>'+
    '<span class="k">Players</span><span>Child A, Child B</span><button class="btn sm" data-act="noop" data-v="Add or remove a child for this session. Not wired in the mock-up.">Change</button></div></div>';}
  h+='</div><div><h4>Earlier</h4><div class="item"><div class="ti">Session '+(sessionNo-1)+'</div><div class="de">The Jellybean Bridge, 3 pictures, 9 choices</div></div><div class="item"><div class="ti">Session '+(sessionNo-2)+'</div><div class="de">Meeting Bramble, 2 pictures, 6 choices</div></div>'+
  '<button class="btn" data-act="noop" data-v="A new campaign asks for a name and the adventure, then goes to Get ready. A first run asks for the PIN before this page. Not wired in the mock-up.">+ New campaign</button></div></div>';
  return h;
}

/* ---------- get ready ---------- */
function deviceCell(seat){
  if(s.paired[seat]) return '<span class="pill p-good">Connected</span> '+(seat==="T"?"showing Pip and Luna":"showing "+nm(seat))+'<br><button class="btn sm ghost" data-act="unpair" data-v="'+seat+'">Use a different tablet</button>';
  return '<div style="font-size:13px;color:var(--soft)">On the tablet open <b>192.168.1.20:8420/child</b> and type</div><div class="code">'+s.codes[seat]+'</div><div style="font-size:13px;color:var(--soft)">Waiting for the tablet…</div>';
}
function childRow(seat){
  var label=seat==="A"?"Child A":"Child B", ch=seat==="A"?"Pip the Brave Mouse":"Luna Sparklehoof", a=s.avatar[seat];
  var h='<div class="child-row" style="'+(s.shared?"grid-template-columns:84px 1fr":"")+'"><div>'+(a==="making"?'<span class="av" style="width:72px;height:72px;background:#d9d2ee;color:#6b6480;font-size:12px" id="av-t">'+fmt(s.avSec)+'</span>':av(seat,72))+'</div><div><b>'+label+'</b> plays<br><input class="f" value="'+ch+'" style="max-width:260px;margin:4px 0" title="Renaming keeps the character and its picture"><div class="row" style="gap:6px">';
  if(a==="kept") h+='<span style="font-size:13px;color:var(--soft)">Picture kept from last time.</span><button class="btn sm" data-act="avnew" data-v="'+seat+'">New picture</button>';
  else if(a==="making") h+='<span style="font-size:13px;color:var(--soft)">Making a new picture… usually about a minute. The old one stays until you choose.</span>';
  else if(a==="review") h+='<span style="font-size:13px;flex-basis:100%">A new picture is ready:</span><button class="btn sm pri" data-act="avok" data-v="'+seat+'">Looks good</button><button class="btn sm" data-act="avnew" data-v="'+seat+'">Try again</button><button class="btn sm ghost" data-act="avkeep" data-v="'+seat+'">Keep the old one</button>';
  else h+='<span class="pill p-good">New picture approved</span><button class="btn sm" data-act="avnew" data-v="'+seat+'">New picture</button>';
  h+='<button class="btn sm" data-act="noop" data-v="Shows the saved characters with their pictures (Pip, Luna, Sir Wobble) and a field for a new name. Not wired in the mock-up.">Other character</button></div></div>';
  if(!s.shared) h+='<div>'+deviceCell(seat)+'</div>';
  return h+'</div>';
}
function ready(){
  var n=okPics().length;
  var h='<div class="grid"><div class="box"><h4>Players'+(s.shared?"":" and their tablets")+'</h4>'+childRow("A")+childRow("B");
  if(s.shared) h+='<div class="child-row" style="grid-template-columns:84px 1fr"><div style="font-size:13px;color:var(--soft)">The shared tablet</div><div>'+deviceCell("T")+'</div></div>';
  h+='</div><div class="box"><h4>Pictures for tonight · '+n+' approved</h4><div class="row" style="align-items:flex-start">';
  s.pics.forEach(function(p){
    h+='<div style="width:128px">';
    if(p.state==="making") h+=pic(null,"120px",78,"")+'<div style="font-size:12.5px;color:var(--soft)">'+esc(p.title)+'<br>making… <span data-sec="'+p.id+'">'+fmt(p.sec)+'</span></div>';
    else if(p.state==="review") h+=pic(p.title,"120px",78)+'<div class="row" style="gap:4px;margin-top:3px"><button class="btn sm pri" data-act="rok" data-v="'+p.id+'">Looks good</button><button class="btn sm" data-act="rredo" data-v="'+p.id+'">Try again</button></div>';
    else h+=pic(p.title,"120px",78)+'<div style="font-size:12.5px;color:var(--good)">Approved <button class="btn sm ghost" style="padding:0 4px" data-act="rdel" data-v="'+p.id+'">Remove</button></div>';
    h+='</div>';
  });
  h+='</div><div class="row" style="margin-top:10px"><input class="f" data-bind="newPic" style="flex:1;min-width:150px" value="'+esc(s.newPic)+'" placeholder="Add a picture, e.g. a pillow fort castle"><button class="btn" data-act="mkready">Make it</button></div><p style="font-size:13px;color:var(--soft);margin-bottom:0">Only approved pictures can be shown to the children.</p></div></div>';
  var all=seats().every(function(x){return s.paired[x];}),left=seats().filter(function(x){return !s.paired[x];}).length;
  h+='<div class="foot"><span class="pill '+(all?"p-good":"p-warn")+'">'+(all?(s.shared?"Tablet connected":"Both tablets connected"):"Waiting for "+left+(left>1?" tablets":" tablet"))+'</span><span class="pill p-good">'+n+' pictures approved</span><span class="pill '+(s.mic==="on"?"p-good":"p-warn")+'">'+(s.mic==="on"?"Microphone listening":"Microphone paused")+'</span><span style="margin-left:auto"></span><button class="btn pri big" data-act="start">Start playing</button></div>';
  return h;
}

/* ---------- play ---------- */
function mini(seat){
  var b=s.buttons,sp=shown(),cur=curTurn();
  var head=seat==="T"?av("A",18)+av("B",18)+"Pip and Luna":av(seat,18)+nm(seat);
  if(!s.paired[seat]) return '<div class="mini off"><div class="who">'+head+'</div><div class="wait" style="margin-top:26px;text-align:center">Not connected'+(s.devCode===seat?'<br>code '+s.codes[seat]:'')+'</div></div>';
  var h='<div class="mini'+(seat==="T"?" wide":"")+'"><div class="who">'+head+'</div>'+pic(sp?sp.title:null,"100%",48,sp?sp.title:s.scene);
  if(b&&(b.forSeat==="all"||b.forSeat===seat||seat==="T")){
    h+='<div class="q">'+(seat==="T"&&b.forSeat!=="all"?'<span class="tag">'+nm(b.forSeat)+'</span> ':'')+esc(b.q)+'</div>';
    b.c.forEach(function(c,i){h+='<div class="cb '+(b.picks[seat]===i?"sel":"")+'">'+esc(c)+'</div>';});
  } else if(b){h+='<div class="wait">'+nm(b.forSeat)+' is choosing</div>';}
  if(s.turn) h+='<div class="turn">'+(b&&b.forSeat==="all"?"Everyone chooses":(cur===seat?"Your turn!":nm(cur)+"'s turn"))+'</div>';
  return h+'</div>';
}
function nowBar(){
  var sp=shown(),b=s.buttons,cur=curTurn();
  var h='<div class="now"><div><div class="lab">On the children\'s screen'+(s.shared?"":"s")+'</div><div class="minis">'+seats().map(mini).join("")+'</div></div>';
  /* scene + pictures */
  h+='<div><div class="lab">Scene</div><div style="font-weight:700;font-size:17px">'+esc(s.scene)+'</div><div style="color:var(--soft);font-size:14px;min-height:20px">'+esc(s.activity||"")+'</div>';
  var match=okPics().filter(function(p){return p.title===s.scene;})[0];
  if(sp&&sp.title!==s.scene){
    h+='<div style="margin:5px 0"><span class="pill p-warn">Picture is still '+esc(sp.title)+'</span> ';
    if(match) h+='<button class="btn sm pri" data-act="show" data-v="'+match.id+'">Show the matching picture</button>';
    else if(s.making) h+='<span style="font-size:13px;color:var(--soft)">new one being made</span>';
    else h+='<button class="btn sm pri" data-act="picnow">Make a picture of this</button>';
    h+='</div>';
  } else h+='<div style="font-size:13px;color:var(--soft);margin:5px 0">Picture showing: <b>'+(sp?esc(sp.title):"none")+'</b></div>';
  h+='<div class="row" style="gap:5px">';
  okPics().forEach(function(p){h+='<button class="thumb '+(p.id===s.shownId?"on":"")+'" data-act="show" data-v="'+p.id+'" title="Show: '+esc(p.title)+'">'+pic(p.title,"52px",36,"")+'</button>';});
  h+='<button class="btn sm" data-act="picnow"'+(s.making?" disabled":"")+'>'+(s.making?"Being made…":"+ New picture")+'</button></div></div>';
  /* buttons */
  h+='<div><div class="lab">Buttons up</div>';
  if(s.pending){
    h+='<div class="item warn" style="margin-bottom:6px"><b>'+pickers().join(" and ")+(nPicks()>1?" have":" has")+' already picked.</b> Replacing loses '+(nPicks()>1?"those picks":"that pick")+'.<div class="acts"><button class="btn sm pri" data-act="keepcur">Keep the current buttons</button><button class="btn sm" data-act="replace">Replace anyway</button></div></div>';
  }
  if(!b){
    h+='<div class="empty">None. Ask something below, or use an idea.</div>';
    if(s.last) h+='<div class="hist" style="margin:8px 0 0">Just now: '+esc(s.last.line)+' <button class="btn sm" data-act="undo">Undo</button></div>';
  } else {
    h+='<div style="font-weight:600'+(s.pending?";display:none":"")+'">'+esc(b.q)+(b.forSeat!=="all"?' <span class="pill p-info">only '+nm(b.forSeat)+'</span>':'')+'</div>';
    b.c.forEach(function(c,i){
      var who="";seats().forEach(function(x){if(b.picks[x]===i) who+=(x==="T"?'<span class="pill p-info">picked</span>':av(x,22));});
      h+='<div class="choice"><span class="t">'+esc(c)+'</span>'+who+'<button class="btn sm" data-act="happened" data-v="'+i+'">This happens</button></div>';
    });
    if(!s.pending){var need=s.shared?1:(b.forSeat==="all"?2:1);
      h+='<div class="row" style="margin-top:5px"><span style="font-size:13px;color:var(--soft)">'+nPicks()+' of '+need+' picked</span><span style="margin-left:auto"></span><button class="btn sm" data-act="done">Take the buttons down</button></div>';}
  }
  h+='</div><div><div class="lab">Turn</div>';
  if(s.turn){var nx=s.turn.order[(s.turn.i+1)%s.turn.order.length];h+='<div class="row">'+av(cur,30)+'<span><b>'+nm(cur)+'</b><br><span style="font-size:12.5px;color:var(--soft)">Round '+s.turn.round+'</span></span></div><div style="margin-top:6px"><button class="btn sm pri" data-act="next">Next: '+nm(nx)+'</button></div><div style="margin-top:4px"><button class="btn sm" data-act="endenc">End turns</button></div>';}
  else h+='<div class="empty">No turns</div><div style="margin-top:6px"><button class="btn sm" data-act="startenc">Start turns</button></div>';
  return h+'</div></div>';
}
function composer(){
  var c=s.comp,f=effFor(),tc=turnChild();
  var g=sug();
  var h='<div class="box"><h4>Ask the children</h4><div class="sugg"><div style="flex:1"><div class="k">Suggested for this moment'+(tc?" · "+nm(tc)+"'s turn":"")+'</div><div class="ti">'+esc(g.q)+'</div><div class="de"><b>'+g.c.map(esc).join(" · ")+'</b></div></div><div class="row" style="gap:6px"><button class="btn sm pri" data-act="sugshow">Show buttons</button><button class="btn sm" data-act="sugedit">Change first</button><button class="btn sm ghost" data-act="sugnext">Another</button></div></div><div class="row" style="margin-bottom:8px"><span style="font-size:13px;color:var(--soft)">One tap:</span><button class="btn sm" data-act="preset" data-v="yn">Yes / No</button>';
  s.recent.forEach(function(r,i){h+='<button class="btn sm" data-act="preset" data-v="r'+i+'">Again: '+esc(r.q.length>26?r.q.slice(0,24)+"…":r.q)+'</button>';});
  h+='</div><input class="f" data-bind="q" value="'+esc(c.q)+'"><div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;margin:6px 0">';
  for(var i=0;i<4;i++) h+='<input class="f" data-bind="c'+i+'" value="'+esc(c.c[i])+'" placeholder="Choice '+(i+1)+(i<2?"":" (optional)")+'">';
  h+='</div><div class="row"><span style="font-size:13.5px;color:var(--soft)">For</span><span class="seg">';
  [["all","Everyone"],["A","Pip"],["B","Luna"]].forEach(function(x){h+='<button data-act="for" data-v="'+x[0]+'" class="'+(f===x[0]?"on":"")+'">'+x[1]+'</button>';});
  h+='</span>'+(tc&&c.forSeat==="auto"?'<span style="font-size:13px;color:var(--soft)">'+nm(tc)+'\'s turn</span>':'')+'<span style="margin-left:auto"></span>';
  if(c.ideaId) h+='<button class="btn ghost sm" data-act="clearcomp">Clear</button>';
  h+='<button class="btn pri" data-act="send">'+(s.buttons?"Replace the buttons":"Show buttons")+'</button></div></div>';
  return h;
}
function tools(){
  var t=s.tool,d=s.draft,h='<div class="box" style="margin-top:12px"><div class="tabs">';
  [["story","Story"],["encounter","Turn order"],["heard","What I heard"]].forEach(function(x){h+='<button data-act="tool" data-v="'+x[0]+'" class="'+(t===x[0]?"on":"")+'">'+x[1]+'</button>';});
  h+='</div>';
  if(t==="story"){
    var sd=d.scene!==null&&d.scene!==s.scene, ad=d.activity!==null&&d.activity!==s.activity;
    h+='<div class="kv"><span class="k">Scene</span><span><input class="f" data-bind="scene" value="'+esc(d.scene!==null?d.scene:s.scene)+'">'+(sd?'<span class="pill p-warn" style="margin-top:3px">Not on the screens yet</span>':'')+'</span><button class="btn sm '+(sd?"pri":"")+'" data-act="setscene">Set</button>'+
       '<span class="k">Activity</span><span><input class="f" data-bind="activity" value="'+esc(d.activity!==null?d.activity:s.activity)+'">'+(ad?'<span class="pill p-warn" style="margin-top:3px">Not set yet</span>':'')+'</span><button class="btn sm '+(ad?"pri":"")+'" data-act="setact">Set</button>'+
       '<span class="k">Who is here</span><span>'+s.cast.map(function(x){return '<span class="pill p-info" style="margin:0 4px 4px 0">'+esc(x)+'</span>';}).join("")+'</span><button class="btn sm" data-act="noop" data-v="Opens a name and a private note, with a choice of friend or silly enemy. Not wired in the mock-up.">+ Add</button>'+
       '<span class="k">Adventure</span><span style="color:var(--soft)">a castle · a friendly dragon · gentle</span><span></span></div>';
  } else if(t==="encounter"){
    var order=s.turn?s.turn.order:(s.enemy?["A","E","B"]:["A","B"]);
    h+='<div class="row">';order.forEach(function(x,i){h+='<span class="row" style="gap:4px;padding:4px 8px;border-radius:999px;'+(s.turn&&i===s.turn.i?"background:var(--accent-soft);font-weight:700":"")+'">'+av(x,24)+nm(x)+'</span>'+(i<order.length-1?"→":"");});
    h+='</div><div class="row" style="margin-top:8px">'+(s.enemy?'':'<button class="btn sm" data-act="addenemy">+ Add Grumble the Sock Goblin</button>')+'<button class="btn sm" data-act="noop" data-v="Drag a name to change the order, or type a new creature to add it to the story and the order in one step. Not wired in the mock-up.">Change the order</button></div><p style="font-size:13.5px;color:var(--soft);margin-bottom:0">Start, Next and End are in the top bar. While turns run, new buttons go to the child whose turn it is unless you choose Everyone.</p>';
  } else {
    h+='<div style="font-size:14px"><div><span style="color:var(--soft)">4 s ago</span> &nbsp;I want to tiptoe across!</div><div><span style="color:var(--soft)">19 s ago</span> &nbsp;The snail looks at you with big slow eyes.</div><div><span style="color:var(--soft)">41 s ago</span> &nbsp;Is the goblin nice?</div></div>';
  }
  return h+'</div>';
}
function tray(){
  var h='<div class="box traybox"><div class="row" style="margin-bottom:6px"><h4 style="margin:0">Waiting for you · '+waiting()+'</h4></div><div class="row" style="margin-bottom:8px;font-size:13px;color:var(--soft)"><span style="width:52px">Ideas</span><span class="seg">';
  ["Off","Calm","Normal","Busy"].forEach(function(p){h+='<button data-act="pace" data-v="'+p+'" class="'+(s.pace===p?"on":"")+'">'+p+'</button>';});
  h+='</span></div><div class="row" style="margin-bottom:8px;font-size:13px;color:var(--soft)"><span style="width:52px">Pictures</span><span class="seg"><button data-act="picpace" data-v="ask" class="'+(s.picPace==="ask"?"on":"")+'">When I ask</button><button data-act="picpace" data-v="auto" class="'+(s.picPace==="auto"?"on":"")+'">Every 5 min</button></span></div>';
  h+='<div class="row" style="margin-bottom:8px"><input class="f" data-bind="steer" style="flex:1;min-width:120px" value="'+esc(s.steer)+'" placeholder="Tell the helper, e.g. more silly, no fighting"><button class="btn" data-act="suggest">Give me an idea</button></div>';
  if(s.steerShown) h+='<div style="font-size:13px;margin:-2px 0 8px"><span class="pill p-info">Helper told: '+esc(s.steerShown)+'</span></div>';
  h+='<div class="tray">';
  if(s.making) h+='<div class="item"><div class="row">'+pic(null,"64px",44,"")+'<div><div class="k">Picture being made</div><div class="ti">'+esc(s.making.title)+'</div><div class="de" id="mk-t">'+fmt(s.making.sec)+' so far · usually about a minute</div></div></div></div>';
  if(!waiting()) h+='<p class="empty">Nothing is waiting. Ideas and new pictures line up here, newest first. Nothing here is on a child screen until you tap.</p>';
  s.tray.slice().reverse().forEach(function(it){
    if(it.type==="pic"){
      h+='<div class="item"><div class="row" style="align-items:flex-start">'+pic(it.title,"92px",62)+'<div style="flex:1"><div class="k">New picture'+(it.auto?" (made by the timer)":"")+'</div><div class="ti">'+esc(it.title)+'</div><div class="acts"><button class="btn sm pri" data-act="approve" data-v="'+it.id+'">Show the children</button><button class="btn sm" data-act="keep" data-v="'+it.id+'">Keep for later</button><button class="btn sm ghost" data-act="toss" data-v="'+it.id+'">Throw away</button></div></div></div></div>';
    } else {
      h+='<div class="item"><div class="k">'+it.label+'</div><div class="ti">'+esc(it.title)+'</div><div class="de">'+esc(it.detail)+(it.choices?' <b>'+it.choices.map(esc).join(" · ")+'</b>':'')+'</div>';
      if(it.editing) h+='<div class="acts"><span class="pill p-warn">Being changed in '+(it.kind==="buttons"?"Ask the children":"Story")+'</span><button class="btn sm ghost" data-act="toss" data-v="'+it.id+'">Throw away</button></div>';
      else h+='<div class="acts"><button class="btn sm pri" data-act="use" data-v="'+it.id+'">'+(it.kind==="buttons"?"Show buttons":"Use")+'</button><button class="btn sm" data-act="edit" data-v="'+it.id+'">Change first</button><button class="btn sm ghost" data-act="toss" data-v="'+it.id+'">Throw away</button></div>';
      h+='</div>';
    }
  });
  return h+'</div></div>';
}
function play(){return nowBar()+'<div class="grid playgrid"><div>'+composer()+tools()+'</div>'+tray()+'</div>';}
function wrap(){
  return '<div class="box homecard"><div><h4>Session '+sessionNo+' is saved</h4><p style="margin-top:0"><b>The story so far.</b> The heroes crossed the Jellybean Bridge, tickled Grumble the Sock Goblin until he gave the sock back, and followed the humming into the Glow-worm Cave.</p><p style="color:var(--soft);font-size:14px">'+(s.history.length?("Tonight: "+s.history.map(esc).join(" · ")):"Tonight's choices are listed here.")+'</p><p style="color:var(--soft);font-size:14px">The children\'s tablets are back on the code screen. Next time their codes show by themselves on the Get ready screen.</p><button class="btn pri big" data-act="wrapdone">Done</button></div><div><h4>Pictures shown tonight</h4><div class="row">'+pic("The Jellybean Bridge","104px",70)+pic("The Glow-worm Cave","104px",70)+'</div></div></div>';
}

function render(){
  var body=s.screen==="home"?home():s.screen==="ready"?ready():s.screen==="play"?play():wrap();
  document.getElementById("frame").innerHTML=top()+pops()+'<div class="m-body">'+body+'</div>';
  var m='<span>Play a moment:</span>';
  if(s.screen==="ready"){
    seats().forEach(function(x){if(!s.paired[x]) m+='<button data-m="pair" data-v="'+x+'">'+(x==="T"?"Someone types the code on the tablet":(x==="A"?"Child A":"Child B")+" types the code")+'</button>';});
    if(s.avatar.A==="making"||s.avatar.B==="making") m+='<button data-m="avready">The new character picture is ready</button>';
    if(s.pics.some(function(p){return p.state==="making";})) m+='<button data-m="rready">The prepared picture is ready</button>';
  } else if(s.screen==="play"){
    m+='<button data-m="idea">An idea arrives</button><button data-m="picks">'+(s.shared?"The children pick on the tablet":"Both children pick (different things)")+'</button>';
    if(s.making) m+='<button data-m="picarrive">The picture arrives</button>';
    m+='<button data-m="autopic">A timer picture arrives</button>';
    if(s.devCode) m+='<button data-m="repair">The new code is typed on the tablet</button>';
    m+='<button data-m="busy">Jump to a busy moment</button>';
  }
  m+='<span style="margin-left:14px">Jump to a screen:</span>';
  [["home","Home"],["ready","Get ready"],["play","Play"],["wrap","Wrap up"]].forEach(function(x){m+='<button data-m="goto" data-v="'+x[0]+'" class="plain">'+x[1]+'</button>';});
  m+='<button data-m="reset" class="plain">Start over</button>';
  document.getElementById("moments").innerHTML=m;
}
function addIdea(){var d=IDEAS[ideaAt%IDEAS.length];ideaAt++;var it={type:"idea",id:s.nid++};for(var k in d) it[k]=d[k];s.tray.push(it);}
function doShow(q,c,forSeat,ideaId){
  s.buttons={q:q,c:c,forSeat:forSeat,picks:{}};s.pending=null;s.last=null;
  var yn=c.length===2&&c[0]==="Yes"&&c[1]==="No";
  if(!yn&&!s.recent.some(function(r){return r.q===q;})){s.recent.unshift({q:q,c:c});s.recent=s.recent.slice(0,2);}
  if(ideaId){var i=find(ideaId);if(i>=0) s.tray.splice(i,1);}
}
function tryShow(q,c,forSeat,ideaId,msg){
  if(s.buttons&&nPicks()>0){s.pending={q:q,c:c,forSeat:forSeat,ideaId:ideaId,msg:msg};say("A pick is already in, so it asks first. The same rule holds for every way of putting buttons up. Today the pick is dropped silently.");return false;}
  doShow(q,c,forSeat,ideaId);say(msg);return true;
}
function finishRound(line){
  s.last={line:line,buttons:s.buttons,turn:s.turn?{order:s.turn.order,i:s.turn.i,round:s.turn.round}:null};
  s.history.push(line);s.buttons=null;s.pending=null;
}
var acts={
  noop:function(v){say(v||"Not wired in the mock-up.");},
  noopw:function(){say("The count of things waiting for you is always in the top bar. The tray on the right holds them, newest first.");},
  opts:function(){s.opts=!s.opts;},
  shared:function(v){s.shared=v==="1";say(s.shared?"One shared screen: Get ready shows one code for the tablet, and Play shows one tablet with both characters.":"One tablet per child.");},
  same:function(){s.screen="ready";say("One tap made Session "+sessionNo+" with last time's players, characters, pictures and options. Today that takes about 8 clicks and 5 typed fields.");},
  mic:function(){s.mic=s.mic==="on"?"paused":"on";say(s.mic==="on"?"Listening again. The pill shows when it last heard something, so you know it works.":"Paused. One control, one state: no separate notice to dismiss.");},
  unpair:function(v){s.paired[v]=false;s.codes[v]=String(1000+Math.floor(Math.random()*9000));say("A fresh code is shown for that seat and the old tablet is signed out.");},
  avnew:function(v){s.avatar[v]="making";s.avSec=0;say("The slot shows a timer while the picture is made. The row does not change size, and the old picture stays in use until you choose.");},
  avok:function(v){s.avatar[v]="new";say("Approved. The child's tablet shows the new picture.");},
  avkeep:function(v){s.avatar[v]="kept";},
  mkready:function(){var t=s.newPic.trim();if(!t){say("Type what the picture should show first.");return;}s.pics.push({id:s.nid++,title:t.charAt(0).toUpperCase()+t.slice(1),state:"making",sec:0});s.newPic="";say("The new picture has its own slot with a timer. Nothing else on the page moves.");},
  rok:function(v){s.pics.forEach(function(p){if(String(p.id)===v) p.state="ok";});say("Approved. It can now be shown during play with one tap.");},
  rredo:function(v){s.pics.forEach(function(p){if(String(p.id)===v){p.state="making";p.sec=0;}});},
  rdel:function(v){s.pics=s.pics.filter(function(p){return String(p.id)!==v;});if(!shown()) s.shownId=null;},
  start:function(){s.screen="play";seats().forEach(function(x){s.paired[x]=true;});say("Play opens at the top. The top bar answers the glance questions without scrolling, and it keeps the same height whatever happens.");},
  tool:function(v){s.tool=v;},
  "for":function(v){s.comp.forSeat=v;},
  pace:function(v){s.pace=v;say("Ideas: "+v+". Applied at once, no Save button. Exact seconds stay in Settings.");},
  picpace:function(v){s.picPace=v;say(v==="ask"?"Pictures are made only when you ask.":"A picture is made by the timer every 5 minutes, never during turns. Each one waits in the tray, marked as made by the timer.");},
  preset:function(v){if(v==="yn") tryShow(s.comp.q==="What do you do?"?"Yes or no?":s.comp.q,["Yes","No"],effFor(),null,"Yes / No is up in one tap.");else{var r=s.recent[+v.slice(1)];tryShow(r.q,r.c,effFor(),null,"The earlier question is up again in one tap.");}},
  send:function(){var c=s.comp.c.filter(function(x){return x.trim();});if(c.length<2){say("Type at least two choices, or use Yes / No.");return;}if(!s.comp.q.trim()){say("The question is empty. Today that sends buttons with no question; here it asks for one.");return;}
    if(tryShow(s.comp.q,c,effFor(),s.comp.ideaId,"Buttons are up. Who picked what shows in the top bar, next to the tablets.")) s.comp={q:"What do you do?",c:["","","",""],forSeat:"auto",ideaId:null};},
  sugshow:function(){var g=sug();if(tryShow(g.q,g.c,effFor(),null,"The suggested set is on the tablets in one press. It was made ahead from the scene and what was just said, so there was no wait. A fresh one takes its place.")) sugAt++;},
  sugedit:function(){var g=sug();s.comp={q:g.q,c:g.c.concat(["","","",""]).slice(0,4),forSeat:s.comp.forSeat,ideaId:null};sugAt++;say("The suggested set is loaded into the fields below as a draft. Change a word or who it is for, then Show buttons.");},
  sugnext:function(){sugAt++;say("A different suggestion. In the app a new one takes a few seconds to arrive; the old one stays until it does.");},
  clearcomp:function(){var i=find(s.comp.ideaId);if(i>=0) s.tray[i].editing=false;s.comp={q:"What do you do?",c:["","","",""],forSeat:"auto",ideaId:null};say("Cleared. The idea is back in the tray as it was.");},
  replace:function(){var p=s.pending;doShow(p.q,p.c,p.forSeat,p.ideaId);if(p.ideaId&&s.comp.ideaId===p.ideaId) s.comp={q:"What do you do?",c:["","","",""],forSeat:"auto",ideaId:null};say("Replaced, on purpose.");},
  keepcur:function(){s.pending=null;say("The current buttons and picks stay. What you typed is still in Ask the children.");},
  happened:function(v){var b=s.buttons;var who=Object.keys(b.picks).map(function(k){return (k==="T"?"tablet":nm(k))+": "+b.c[b.picks[k]];}).join(", ");
    finishRound(b.q+" → "+(who?who+" → ":"")+"happened: "+b.c[+v]);var moved="";
    if(s.turn&&b.forSeat!=="all"){advance();moved=" The turn moves to "+nm(curTurn())+", and the Next button names who follows, so nobody is skipped.";}
    say("The round is kept for the story and the buttons clear on the tablets."+moved+" Undo is there for a slip of the finger.");},
  done:function(){finishRound(s.buttons.q+" → taken down");say("Buttons taken down without typing what happened. Undo brings them back.");},
  undo:function(){s.buttons=s.last.buttons;if(s.last.turn) s.turn=s.last.turn;s.history.pop();s.last=null;say("Back as it was: the buttons and the picks are on the tablets again.");},
  setscene:function(){if(s.draft.scene===null||!s.draft.scene.trim()){say("Change the scene text first.");return;}s.scene=s.draft.scene.trim();s.draft.scene=null;dropDraftIdea("scene");say("Scene set. The activity is left alone. If the picture no longer matches, the top bar says so and offers the next step.");},
  setact:function(){if(s.draft.activity===null){say("Change the activity text first.");return;}s.activity=s.draft.activity.trim();s.draft.activity=null;dropDraftIdea("activity");say("Activity set.");},
  show:function(v){s.shownId=+v;say("That picture is on the children's screen"+(s.shared?"":"s")+" now. The ring marks the one showing.");},
  picnow:function(){s.making={title:s.scene,sec:0};say("The tray shows what is being made and for how long, so a minute's wait does not look stuck. The count in the top bar includes it.");},
  startenc:function(){s.turn={order:s.enemy?["A","E","B"]:["A","B"],i:0,round:1};say("Turns are on. Each tablet says whose turn it is; new buttons go to that child unless you choose Everyone. The order can be changed in the Turn order tab.");},
  addenemy:function(){s.enemy=true;if(s.cast.indexOf("Grumble the Sock Goblin (silly enemy)")<0) s.cast.push("Grumble the Sock Goblin (silly enemy)");if(s.turn&&s.turn.order.indexOf("E")<0) s.turn.order.splice(1,0,"E");say("Grumble joins the story and the turn order in one step. Today he must be added in a different panel first.");},
  next:function(){advance();},
  endenc:function(){s.turn=null;},
  suggest:function(){if(s.steer.trim()){s.steerShown=s.steer.trim();s.steer="";}addIdea();say("The new idea is at the top of the tray. The note you gave the helper stays visible.");},
  use:function(v){var i=find(v),it=s.tray[i];
    if(it.kind==="buttons"){tryShow(it.title,it.choices,turnChild()||"all",it.id,"Buttons are on the children's screens. One tap, and nothing on the page moved.");return;}
    s.tray.splice(i,1);
    if(it.kind==="scene"){s.scene=it.title;say("Scene set by your tap. The top bar warns that the picture is still the old one and offers the matching picture.");}
    else if(it.kind==="enemy"){acts.addenemy();say("Added to who is here.");}
    else {s.activity=it.title;say("Activity set.");}},
  edit:function(v){var i=find(v),it=s.tray[i];
    if(it.kind==="buttons"){if(s.comp.c.some(function(x){return x.trim();})){say("Ask the children already holds something you typed. Send or clear it first, so nothing is overwritten.");return;}
      s.comp={q:it.title,c:it.choices.concat(["","","",""]).slice(0,4),forSeat:"auto",ideaId:it.id};it.editing=true;say("The idea is loaded into Ask the children as a draft. Nothing is on the tablets until you press Show buttons.");}
    else if(it.kind==="scene"||it.kind==="activity"){s.draft[it.kind]=it.title;s.draft.from=it.id;it.editing=true;s.tool="story";say("Loaded into Story as a draft, marked as not on the screens yet. Only Set makes it live.");}
    else {s.tool="story";say("In the app the name and note open under Who is here to change before adding. Not wired in the mock-up.");}},
  toss:function(v){var i=find(v),it=s.tray[i];if(it.editing){if(s.comp.ideaId===it.id) s.comp={q:"What do you do?",c:["","","",""],forSeat:"auto",ideaId:null};if(s.draft.from===it.id) s.draft={scene:null,activity:null,from:null};}s.tray.splice(i,1);say("Thrown away. Today the only way is to wait two minutes for it to expire.");},
  approve:function(v){var i=find(v),it=s.tray[i];var p={id:s.nid++,title:it.title,state:"ok"};s.pics.push(p);s.shownId=p.id;s.tray.splice(i,1);say("The picture is on the children's screens and joins tonight's pictures.");},
  keep:function(v){var i=find(v),it=s.tray[i];s.pics.push({id:s.nid++,title:it.title,state:"ok"});s.tray.splice(i,1);say("Approved and kept in the picture strip in the top bar, without showing it yet.");},
  dev:function(v){if(s.screen!=="play"){say("On Get ready the row already shows the tablet and its code.");return;}if(s.pop==="dev"&&s.dev===v){s.pop=null;return;}s.pop="dev";s.dev=v;say("During play a tablet can be reconnected, and a character renamed, without leaving the page. It opens over the page, so nothing below moves. Today neither is possible once play has started.");},
  devcode:function(){s.devCode=s.dev;s.paired[s.dev]=false;s.codes[s.dev]=String(1000+Math.floor(Math.random()*9000));say("A new code for this seat only. The old tablet is signed out, so one child is never on two tablets, and the small tablet in the top bar shows it as not connected.");},
  popclose:function(){s.pop=null;},
  endask:function(){s.pop="end";say("End asks once, and the safe answer is the main button.");},
  end:function(){s.screen="wrap";s.pop=null;s.buttons=null;s.pending=null;say("Ended. The tablets are cleared first, then the story is written.");},
  wrapdone:function(){sessionNo++;fresh();say("Home now shows Session "+(sessionNo-1)+" as last time.");}
};
function dropDraftIdea(kind){var i=find(s.draft.from);if(i>=0&&s.tray[i].kind===kind){s.tray.splice(i,1);s.draft.from=null;}}
var moments={
  pair:function(v){s.paired[v]=true;say("The row turns to Connected by itself, the moment the code is typed. Today it can stay on 'not paired' for up to a minute.");},
  avready:function(){["A","B"].forEach(function(x){if(s.avatar[x]==="making") s.avatar[x]="review";});say("Looks good and Try again sit side by side in the row. Nothing jumped.");},
  rready:function(){s.pics.forEach(function(p){if(p.state==="making") p.state="review";});say("The finished picture waits in its slot for your answer.");},
  idea:function(){addIdea();say("The idea joins the top of the tray and the count in the top bar goes up. Nothing else moves.");},
  picks:function(){var b=s.buttons;if(!b){say("Put some buttons up first (Yes / No is one tap).");return;}if(s.shared) b.picks={T:0};else if(b.forSeat==="all") b.picks={A:0,B:b.c.length-1};else b.picks[b.forSeat]=0;say("Each child's face sits on the choice they picked. Press This happens on the one that happens in the story.");},
  picarrive:function(){s.tray.push({type:"pic",id:s.nid++,title:s.making.title});s.making=null;say("The finished picture waits at the top of the tray with its title. It is not on a child screen until you tap.");},
  autopic:function(){s.tray.push({type:"pic",id:s.nid++,title:s.scene,auto:true});say("A picture made by the timer says so, and has a title, so you know what it is.");},
  repair:function(){s.paired[s.devCode]=true;s.devCode=null;s.pop=null;say("Connected again, on the same seat and character, in the middle of play.");},
  busy:function(){s.screen="play";s.pop=null;s.pending=null;seats().forEach(function(x){s.paired[x]=true;});s.enemy=true;if(s.cast.length<2) s.cast.push("Grumble the Sock Goblin (silly enemy)");s.tray=[];addIdea();addIdea();s.tray.push({type:"pic",id:s.nid++,title:"The Pillow Fort Castle"});s.making={title:"The Glow-worm Cave",sec:37};s.turn={order:["A","E","B"],i:0,round:1};doShow("How do you cross the bridge?",["Tiptoe across","Bounce across","Ask the snail"],s.shared?"all":"A",null);s.buttons.picks=s.shared?{}:{A:0};say("The same kind of busy state as the 'today' screenshot below: buttons up for Pip on his turn, his pick in, ideas and pictures waiting, one picture being made.");},
  "goto":function(v){s.screen=v;s.pop=null;if(v==="play") seats().forEach(function(x){s.paired[x]=true;});say("Jumped to the "+({home:"Home",ready:"Get ready",play:"Play",wrap:"Wrap up"})[v]+" screen. In the app you move forward with the big buttons; the steps in the top bar only show where you are.");},
  reset:function(){sessionNo=3;ideaAt=0;fresh();say("Back to the start.");}
};
document.getElementById("frame").addEventListener("click",function(e){var t=e.target.closest("[data-act]");if(!t||t.disabled) return;var a=acts[t.getAttribute("data-act")];if(a){a(t.getAttribute("data-v"));render();}});
document.getElementById("frame").addEventListener("input",function(e){var b=e.target.getAttribute("data-bind");if(!b) return;var v=e.target.value;if(b==="q") s.comp.q=v;else if(b[0]==="c"&&b.length===2) s.comp.c[+b[1]]=v;else if(b==="steer") s.steer=v;else if(b==="scene") s.draft.scene=v;else if(b==="activity") s.draft.activity=v;else if(b==="newPic") s.newPic=v;});
document.getElementById("moments").addEventListener("click",function(e){var t=e.target.closest("[data-m]");if(!t) return;var m=moments[t.getAttribute("data-m")];if(m){m(t.getAttribute("data-v"));render();}});
setInterval(function(){
  if(s.making){s.making.sec++;var el=document.getElementById("mk-t");if(el) el.textContent=fmt(s.making.sec)+" so far · usually about a minute";}
  if(s.avatar.A==="making"||s.avatar.B==="making"){s.avSec++;var a=document.getElementById("av-t");if(a) a.textContent=fmt(s.avSec);}
  s.pics.forEach(function(p){if(p.state==="making"){p.sec++;var e2=document.querySelector('[data-sec="'+p.id+'"]');if(e2) e2.textContent=fmt(p.sec);}});
},1000);
render();
})();
