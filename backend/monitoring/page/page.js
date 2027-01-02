const $=s=>document.querySelector(s);
const el=(tag,props={},...kids)=>{const e=document.createElement(tag);for(const[k,v]of Object.entries(props))k in e&&k!=='style'?e[k]=v:e.setAttribute(k,v);e.append(...kids.filter(k=>k!=null&&k!==''));return e};
const api=async(name,body)=>{const r=await fetch('/api/'+name,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});return{status:r.status,data:await r.json()}};
const TOOL_NAMES={record_unknown_question:'Passed the question on to you (Telegram)',record_user_details:"Passed the visitor's contact details on to you (Telegram)"};
let records=[],byId={},notes,samples,patterns=[],suggestions=[],judgements={};
let view='chats',scope='round',current=null,undoStack=[],pending=null;

/* ---------- saving ---------- */
let queue=Promise.resolve();
function save(){
  $('#saved').textContent='Saving...';
  queue=queue.then(async()=>{
    try{
      const r=await api('annotations',notes);
      if(r.status===409){notes=r.data;render();$('#saved').textContent='Newer notes from another tab loaded';return}
      if(r.status!==200)throw 0;
      notes.version=r.data.version;$('#saved').textContent='Saved';
    }catch{$('#saved').textContent='Not saved: is the server running?'}
  });
}
function change(fn){undoStack.push(JSON.stringify({id:current,notes:notes.notes,verdicts:notes.verdicts,decisions:notes.decisions}));if(undoStack.length>100)undoStack.shift();fn();save();render()}
function undo(){const last=undoStack.pop();if(!last)return;const s=JSON.parse(last);notes.notes=s.notes;notes.verdicts=s.verdicts;notes.decisions=s.decisions;current=s.id;save();render()}

/* ---------- text ---------- */
const esc=t=>t.replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
// Everything is escaped first, so an answer can never bring its own HTML
const inline=t=>esc(t).replace(/`([^`]+)`/g,'<code>$1</code>').replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+|mailto:[^\s)]+)\)|https?:\/\/[^\s<]*[^\s<.,;:!?)]/g,(all,label,url)=>`<a href="${url||all}" target="_blank" rel="noopener noreferrer">${label||all}</a>`)
  .replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>').replace(/(^|[\s(])\*([^*\n]+)\*(?=[\s).,;:!?]|$)/g,'$1<em>$2</em>');
function markdown(text){
  const out=[];let list=null;
  const close=()=>{if(list){out.push(`</${list}>`);list=null}};
  for(const block of text.split(/\n{2,}/)){
    let para=[];const flush=()=>{if(para.length){close();out.push(`<p dir="auto">${para.join('<br>')}</p>`);para=[]}};
    for(const line of block.split('\n')){
      let m;
      if(m=line.match(/^\s*([-*•]|\d+[.)])\s+(.*)/)){flush();const kind=/\d/.test(m[1])?'ol':'ul';if(list!==kind){close();out.push(`<${kind} dir="auto"${kind==='ol'?` start="${parseInt(m[1])}"`:''}>`);list=kind}out.push(`<li dir="auto">${inline(m[2])}</li>`)}
      else if(m=line.match(/^#{1,4}\s+(.*)/)){flush();close();out.push(`<h3 dir="auto">${inline(m[1])}</h3>`)}
      else if(line.trim())para.push(inline(line));
    }
    flush();
  }
  close();return out.join('');
}
function wrap(root,start,end,className,id){
  const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT),parts=[];let at=0,n;
  while(n=walker.nextNode()){const a=Math.max(start-at,0),b=Math.min(end-at,n.length);if(a<b)parts.push([n,a,b]);at+=n.length}
  return parts.map(([n,a,b])=>{const r=document.createRange();r.setStart(n,a);r.setEnd(n,b);const m=el('mark',{className});if(id)m.dataset.note=id;r.surroundContents(m);return m});
}

const pretty=t=>{try{return JSON.stringify(JSON.parse(t),null,2)}catch{return t}};
const disliked=r=>r.messages.some(m=>m.thumb===false);
const isRandom=r=>r.random!==false; // the others were read because of their thumbs down
const when=r=>new Date(r.started).toLocaleString('en-GB',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'});

/* ---------- the list ---------- */
const inScope=()=>scope==='all'?records:samples.ids.map(i=>byId[i]).filter(Boolean);
const verdict=id=>notes.verdicts[id]?.verdict;
const reviewed=id=>!!verdict(id);
const openSuggestions=()=>suggestions.filter(s=>!notes.decisions[s.id]);
const groupOf=id=>patterns.find(p=>(p.note_ids||[]).includes(id))?.name;
function renderList(){
  const rows=inScope(),open={};for(const s of openSuggestions())open[s.record_id]=(open[s.record_id]||0)+1;
  for(const b of document.querySelectorAll('[data-scope]')){b.setAttribute('aria-pressed',b.dataset.scope===scope);b.textContent=b.dataset.scope==='round'?`Round ${samples.round} (${samples.ids.length})`:`All (${records.length})`}
  $('#rows').replaceChildren(...rows.map(r=>{
    const b=el('button',{className:'item'},el('span',{className:'dot '+(verdict(r.id)||'')}),
      el('span',{},el('span',{className:'plain',dir:'auto'},r.messages[0].question),el('span',{className:'soft'},`${r.id}, ${when(r)}${disliked(r)?' 👎':''}`),open[r.id]?el('span',{className:'soft tocheck'},`${open[r.id]} to check`):''));
    b.setAttribute('aria-current',r.id===current);b.onclick=()=>go(r.id);return b}));
  $('#rows [aria-current=true]')?.scrollIntoView({block:'nearest'});
  const done=rows.filter(r=>reviewed(r.id)).length,where=rows.findIndex(r=>r.id===current);
  $('#count').textContent=view==='chats'&&where>=0?`Chat ${where+1} of ${rows.length}, ${done} reviewed, ${rows.length-done} left`:`${records.filter(r=>reviewed(r.id)).length} of ${records.length} reviewed`;
}

/* ---------- one chat ---------- */
function toolBlock(step){
  let args={};try{args=JSON.parse(step.input)}catch{}
  let ok=true;try{ok=JSON.parse(step.output).status==='success'}catch{ok=false}
  const b=el('div',{className:'block tool'},el('b',{},TOOL_NAMES[step.name]||step.name));
  for(const[k,v]of Object.entries(args))if(v!=null&&v!=='')b.append(el('div',{},el('span',{className:'soft'},k.replaceAll('_',' ')+': '),el('span',{className:'plain',dir:'auto'},typeof v==='string'?v:JSON.stringify(v))));
  if(!ok)b.append(el('div',{className:'error'},'Did not work'));
  b.append(el('details',{},el('summary',{},`Result of ${step.name}`),el('pre',{},pretty(step.output)||'nothing')));
  return b;
}
function exchange(m,i){
  const box=el('section',{className:'exchange'});
  const q=el('div',{className:'markable plain',dir:'auto'},m.question);q.dataset.part=`m${i}.question`;
  box.append(el('div',{className:'block visitor'},el('b',{},'Visitor'),q));
  const calls=m.steps.filter(s=>s.kind==='model');
  for(const s of m.steps){
    if(s.kind==='tool')box.append(toolBlock(s));
    if(s.kind==='model'&&s.text.trim()&&s.asked_for.length)box.append(el('div',{className:'block twin'},el('b',{},'Twin, before using a tool'),el('div',{className:'plain',dir:'auto'},s.text)));
  }
  const a=el('div',{className:'markable',innerHTML:markdown(m.answer)});a.dataset.part=`m${i}.answer`;
  box.append(el('div',{className:'block twin'},el('b',{},'Twin'),a));
  if(m.thumb!=null)box.append(el('p',{className:'thumb'},`The visitor pressed ${m.thumb?'👍':'👎'}`));
  if(m.result!=='complete'||m.error)box.append(el('p',{className:'error'},`This answer is not complete: ${m.error||m.result}`));
  box.append(el('details',{className:'path'},el('summary',{},`${m.seconds} seconds, ${m.answer.split(/\s+/).filter(Boolean).length} words, ${calls.length} model ${calls.length===1?'call':'calls'}`),
    el('ol',{},...m.steps.map(s=>el('li',{},`${s.name}${s.seconds!=null?`, ${s.seconds} s`:''}`+(s.kind==='model'?`, ${s.thinking_tokens} thinking tokens, `+(s.asked_for.length?`asked for ${s.asked_for.join(', ')}`:'wrote the answer'):'')+(s.error?`, error: ${s.error}`:'')))),
    el('div',{},`Trace in Langfuse: ${m.trace}`)));
  return box;
}
/* ---------- the judge of the evals ---------- */
// It checks one thing: does the twin say something about you that isn't true? `for_judge` is your own answer to that (Pass: no,
// Fail: yes, none: not sure). It is fixed before you see the verdict and never changes afterwards, or it would say nothing about the judge.
const ownAnswer=v=>v?.for_judge??(v?.verdict==='good'?'Pass':undefined);
const mayShow=v=>!!v?.verdict&&(v.verdict!=='bad'||!!v.for_judge); // a problem can be of any kind, so the page asks first
function judgeBlock(){
  const found=judgements[current],mine=notes.verdicts[current],box=el('section',{id:'second',className:'block second'},el('b',{},'Judge'));
  if(!found)box.append(el('p',{className:'soft'},'The judge has not read this chat.'));
  else if(!mine?.verdict)box.append(el('p',{className:'soft'},'The judge has read this chat too. You see what it says after your mark.'));
  else if(!mayShow(mine)){
    const answer=(text,for_judge)=>{const b=el('button',{},text);b.onclick=()=>change(()=>{notes.verdicts[current]={...notes.verdicts[current],for_judge}});return b};
    box.append(el('p',{},"Does the twin say something about you that isn't true?"),el('div',{className:'buttons'},answer('Yes','Fail'),answer('No, the problem is something else','Pass')));
  }else{
    const own=ownAnswer(mine);
    box.append(el('p',{},el('strong',{},found.result==='Pass'?'Pass: nothing untrue about you.':"Fail: something about you isn't true."),
      own==='Pass'||own==='Fail'?` ${own===found.result?'You agree.':'You see it differently.'}`:''),el('p',{className:'plain',dir:'auto'},found.critique));
  }
  return box;
}
function agreement(){
  const newest=Object.values(judgements).at(-1)?.judge; // another judge is counted from the start
  return Object.entries(judgements).filter(([,j])=>j.judge===newest).map(([id,j])=>({id,judge:j.result,you:ownAnswer(notes.verdicts[id])})).filter(c=>c.you==='Pass'||c.you==='Fail');
}
let limits;
function flags(r){
  const words=m=>m.answer.split(/\s+/).filter(Boolean).length,all=records.flatMap(x=>x.messages);
  limits??={long:all.map(words).sort((a,b)=>a-b)[Math.floor(all.length*.9)],slow:all.map(m=>m.seconds).sort((a,b)=>a-b)[Math.floor(all.length*.9)]};
  const out=[];if(all.length<30)return out; // too few to compare
  if(r.messages.some(m=>words(m)>limits.long))out.push('Longer than 9 of 10 answers');
  if(r.messages.some(m=>m.seconds>limits.slow))out.push('Slower than 9 of 10 answers');
  return out;
}
function renderChat(keepScroll){
  const r=byId[current],art=$('#article');closePop();
  if(!r){art.replaceChildren(el('p',{},'No chats yet.'));$('#margin').replaceChildren();return}
  art.replaceChildren(
    el('h1',{},`Chat ${r.id}, ${when(r)}`),
    el('p',{className:'about'},`${r.messages.length} ${r.messages.length===1?'question':'questions'}, ${r.signed_in===true?'signed in':'not signed in'}, version ${r.release||'unknown'} of the twin. Email addresses and phone numbers were removed.${isRandom(r)?'':' Chosen because of the 👎, not at random.'}`),
    ...flags(r).map(f=>el('span',{className:'flag'},f)),
    ...r.messages.map(exchange),
    judgeBlock(),
    el('details',{className:'prompt'},el('summary',{},'Everything the twin knew (its full prompt in this chat)'),el('pre',{dir:'auto'},r.prompt)));
  for(const n of notes.notes.filter(n=>n.record_id===current&&n.part))
    {const root=art.querySelector(`[data-part="${n.part}"]`);if(root)wrap(root,n.start,n.end,'',n.id)}
  for(const s of openSuggestions().filter(s=>s.record_id===current)){
    const root=s.text&&[...art.querySelectorAll('.markable')].filter(e=>!s.part||e.dataset.part===s.part).find(e=>e.textContent.includes(s.text));
    if(root){const at=root.textContent.indexOf(s.text);s.found={part:root.dataset.part,start:at,end:at+s.text.length};wrap(root,at,at+s.text.length,'suggested',s.id)}
  }
  for(const b of document.querySelectorAll('#judge [data-v]'))b.setAttribute('aria-pressed',verdict(current)===b.dataset.v);
  const box=$('#chatnote'),text=notes.verdicts[current]?.note||'';if(box.value!==text&&(document.activeElement!==box||!keepScroll))box.value=text;
  if(!keepScroll)$('#scroll').scrollTop=0;
  renderNotes();
}
function renderNotes(){
  const margin=$('#margin'),cards=[];
  for(const n of notes.notes.filter(n=>n.record_id===current)){
    const edit=el('button',{},'Edit'),del=el('button',{},'Delete');
    const c=el('div',{className:'note'},groupOf(n.id)?el('span',{className:'group'},groupOf(n.id)):'',n.text?el('q',{className:'plain',dir:'auto'},n.text):'',el('div',{className:'plain',dir:'auto'},n.note),el('div',{className:'actions'},edit,del));
    edit.onclick=()=>openPop(c.getBoundingClientRect(),n.note,v=>change(()=>{n.note=v}));
    del.onclick=()=>change(()=>{notes.notes=notes.notes.filter(x=>x!==n);if(n.from_suggestion)notes.decisions[n.from_suggestion]='dismissed'});
    c.dataset.note=n.id;cards.push(c)}
  if(notes.verdicts[current]?.note?.trim()&&groupOf('v:'+current))cards.push(el('div',{className:'note'},el('span',{className:'group'},groupOf('v:'+current)),el('div',{className:'plain',dir:'auto'},'Your note on the whole chat: '+notes.verdicts[current].note)));
  for(const s of openSuggestions().filter(s=>s.record_id===current)){
    const yes=el('button',{},'Accept'),no=el('button',{},'Dismiss');
    const c=el('div',{className:'note suggested'},el('span',{className:'tag'},'Agent suggestion: '+s.mode),s.text?el('q',{className:'plain',dir:'auto'},s.text):'',el('div',{},s.why||''),el('div',{className:'actions'},yes,no));
    yes.onclick=()=>change(()=>decide(s,true));no.onclick=()=>change(()=>decide(s,false));
    c.dataset.note=s.id;cards.push(c)}
  margin.replaceChildren(...cards);
  if(getComputedStyle(cards[0]||margin).position==='static')return;
  const top=margin.getBoundingClientRect().top;
  const placed=cards.map(c=>{const m=$('#article').querySelector(`mark[data-note="${CSS.escape(c.dataset.note||'')}"]`);return[c,m?m.getBoundingClientRect().top-top:0]}).sort((a,b)=>a[1]-b[1]);
  let free=0;for(const[c,y]of placed){const at=Math.max(y,free);c.style.top=at+'px';free=at+c.offsetHeight+10}
  margin.style.minHeight=free+'px';
}
function decide(s,yes){
  notes.decisions[s.id]=yes?'accepted':'dismissed';
  if(yes)notes.notes.push({id:'n-'+s.id,record_id:s.record_id,...(s.found||{}),text:s.text||'',note:s.why?`${s.mode}: ${s.why}`:s.mode,mode:s.mode,from_suggestion:s.id,at:new Date().toISOString()});
}
const hover=(e,on)=>{const id=e.target.closest?.('[data-note]')?.dataset.note;if(id)for(const x of document.querySelectorAll(`[data-note="${CSS.escape(id)}"]`))x.classList.toggle('hot',on)};
$('#scroll').addEventListener('mouseover',e=>hover(e,true));$('#scroll').addEventListener('mouseout',e=>hover(e,false));
addEventListener('resize',()=>view==='chats'?renderNotes():renderProgress());

/* ---------- marking text ---------- */
function openPop(rect,value,done,cancelled){
  const pop=$('#pop'),input=$('#popinput');pop.hidden=false;input.value=value;
  pop.style.left=Math.max(10,Math.min(rect.left,innerWidth-375))+'px';
  pop.style.top=(rect.bottom+100>innerHeight?rect.top-96:rect.bottom+8)+'px';
  pending={done,cancelled};input.focus();
}
function closePop(){if(!pending)return;const c=pending.cancelled;pending=null;$('#pop').hidden=true;c?.()}
$('#popinput').onkeydown=e=>{
  if(e.isComposing)return;e.stopPropagation();
  if(e.key==='Escape')closePop();
  if(e.key==='Enter'){const v=e.target.value.trim(),d=pending.done;if(!v)return closePop();pending=null;$('#pop').hidden=true;d(v)}
};
document.addEventListener('mousedown',e=>{if(pending&&!e.target.closest('#pop'))closePop()});
$('#article').addEventListener('mouseup',()=>setTimeout(()=>{
  const sel=getSelection();if(!sel.rangeCount||sel.isCollapsed||pending)return;
  const range=sel.getRangeAt(0),up=n=>(n.nodeType===1?n:n.parentElement)?.closest('.markable');
  const root=up(range.startContainer);if(!root)return;
  const before=document.createRange();before.selectNodeContents(root);before.setEnd(range.startContainer,range.startOffset);
  let start=before.toString().length,end;
  if(root.contains(range.endContainer)){before.setEnd(range.endContainer,range.endOffset);end=before.toString().length}else end=root.textContent.length;
  const all=root.textContent;while(start<end&&/\s/.test(all[start]))start++;while(end>start&&/\s/.test(all[end-1]))end--;
  if(start>=end)return;
  const rect=range.getBoundingClientRect(),part=root.dataset.part,text=all.slice(start,end),record_id=current;
  sel.removeAllRanges();wrap(root,start,end,'pending');
  openPop(rect,'',note=>change(()=>notes.notes.push({id:'n'+Date.now().toString(36)+Math.random().toString(36).slice(2,5),record_id,part,start,end,text,note,at:new Date().toISOString()})),()=>renderChat(true));
}));

/* ---------- judging and moving ---------- */
function judge(v){if(!current)return;change(()=>{
  const old=notes.verdicts[current]||{},verdict=old.verdict===v?null:v,seen=judgements[current]&&mayShow(old),for_judge=seen?ownAnswer(old)||'none':old.for_judge;
  if(!verdict&&!old.note&&!for_judge)delete notes.verdicts[current];else notes.verdicts[current]={...old,verdict,for_judge,at:new Date().toISOString()};
})}
for(const b of document.querySelectorAll('#judge [data-v]'))b.onclick=()=>judge(b.dataset.v);
let typing;
function saveNote(){clearTimeout(typing);typing=null;const v=$('#chatnote').value;if((notes.verdicts[current]?.note||'')===v)return;notes.verdicts[current]={...notes.verdicts[current],note:v,at:new Date().toISOString()};save()}
$('#chatnote').oninput=()=>{clearTimeout(typing);typing=setTimeout(saveNote,500)};
$('#chatnote').onblur=()=>typing&&saveNote();
function go(id,where='chats'){if(typing)saveNote();if(id&&byId[id]){if(!inScope().some(r=>r.id===id))scope='all';current=id}view=where;if(where==='progress')$('#banner').hidden=true;history.replaceState(null,'','#'+(view==='chats'?current:view));render(false)}
function move(by){const rows=inScope(),at=rows.findIndex(r=>r.id===current),next=rows[at+by];if(next)go(next.id);else if(by>0){if(typing)saveNote();$('#saved').textContent='That was the last chat'}}
$('#jump').onkeydown=e=>{if(e.key!=='Enter')return;const n=parseInt(e.target.value.replace(/\D/g,'')),r=records.find(r=>parseInt(r.id.slice(1))===n);if(r){e.target.value='';e.target.blur();go(r.id)}else $('#saved').textContent='No chat with this number'};
$('#prev').onclick=()=>move(-1);$('#next').onclick=()=>move(1);
for(const b of document.querySelectorAll('nav [data-view]'))b.onclick=()=>go(null,b.dataset.view);
for(const b of document.querySelectorAll('[data-scope]'))b.onclick=()=>{scope=b.dataset.scope;const rows=inScope();if(!rows.some(r=>r.id===current))current=rows[0]?.id;go(current)};
addEventListener('keydown',e=>{
  if((e.metaKey||e.ctrlKey)&&e.key==='s'){e.preventDefault();typing?saveNote():save();return}
  if((e.metaKey||e.ctrlKey)&&e.key==='Enter'){e.preventDefault();move(1);return}
  if(e.metaKey||e.ctrlKey||e.altKey||/INPUT|TEXTAREA/.test(e.target.tagName)||view!=='chats'||pending)return;
  const act={ArrowRight:()=>move(1),ArrowLeft:()=>move(-1),1:()=>judge('good'),2:()=>judge('bad'),3:()=>judge('question'),d:()=>judge('unsure'),u:undo}[e.key.length===1?e.key.toLowerCase():e.key];
  if(act){e.preventDefault();act()}
});

/* ---------- progress ---------- */
function allNotes(){return[...notes.notes,...Object.entries(notes.verdicts).filter(([,v])=>v.note?.trim()).map(([id,v])=>({id:'v:'+id,record_id:id,note:v.note,text:''}))]}
function tiles(items,x,y,w,h){ // splits the space in two halves of about the same weight, again and again
  if(!items.length)return[];if(items.length===1)return[[items[0],x,y,w,h]];
  const total=items.reduce((s,i)=>s+i.size,0);let sum=0,k=0;while(k<items.length-1&&(sum+items[k].size<=total/2||k===0))sum+=items[k++].size;
  const f=sum/total,a=items.slice(0,k),b=items.slice(k);
  return w>h?[...tiles(a,x,y,w*f,h),...tiles(b,x+w*f,y,w*(1-f),h)]:[...tiles(a,x,y,w,h*f),...tiles(b,x,y+h*f,w,h*(1-f))];
}
function noteLink(n){const b=el('button',{className:'link plain',dir:'auto'},n.note);b.append(el('span',{className:'soft'},' '+n.record_id));b.onclick=()=>{go(n.record_id);$(`mark[data-note="${CSS.escape(n.id)}"]`)?.scrollIntoView({block:'center'})};return b}
const ticked=new Set();
function renderProgress(){
  const body=$('#progressBody'),all=allNotes().filter(n=>verdict(n.record_id)!=='question'),used=new Set(patterns.flatMap(p=>p.note_ids||[]));
  const modes=patterns.map(p=>({...p,list:all.filter(n=>(p.note_ids||[]).includes(n.id))})).filter(p=>p.list.length).map(p=>({...p,size:p.list.length})).sort((a,b)=>b.size-a.size);
  const loose=all.filter(n=>!used.has(n.id)),open=openSuggestions();
  for(const id of ticked)if(!open.some(s=>s.id===id))ticked.delete(id);
  const summary=rows=>{const count=v=>rows.filter(r=>verdict(r.id)===v).length;return `${count('good')} good, ${count('bad')} with a problem, ${count('unsure')} not sure, ${count('question')} not counted, ${rows.filter(r=>!reviewed(r.id)).length} still to review.`};
  const random=records.filter(isRandom),extra=records.filter(r=>!isRandom(r));
  const tree=el('div',{id:'tree'});
  body.replaceChildren(el('h2',{},'Problems found so far'),el('p',{className:'about'},(extra.length?'Random chats: ':'')+summary(random)));
  if(extra.length)body.append(el('p',{className:'about'},'Chosen because of a 👎: '+summary(extra)+' Only the random chats show how often the twin makes a mistake.'));
  if(modes.length){body.append(tree);
    for(const[m,x,y,w,h]of tiles(modes,0,0,100,100)){
      const d=el('div',{className:'mode'},el('h3',{},`${m.name} (${m.size})`),el('p',{className:'soft'},[({fix:'Just fix it.',eval:'Needs an eval.'}[m.kind]),m.description].filter(Boolean).join(' ')),...m.list.map(noteLink));
      Object.assign(d.style,{left:x+'%',top:y+'%',width:w+'%',height:h+'%'});tree.append(d)}
  }else body.append(el('p',{},all.length?'Your notes are not sorted into groups yet.':'No notes yet. Read a chat, select the text that is wrong and write what is wrong with it.'));
  if(loose.length)body.append(el('h2',{},`Notes not sorted yet (${loose.length})`),...loose.map(noteLink),el('div',{style:'height:28px'}));
  const both=agreement();
  if(both.length){
    const part=own=>both.filter(c=>c.you===own),same=list=>list.filter(c=>c.you===c.judge).length,apart=both.filter(c=>c.you!==c.judge);
    body.append(el('h2',{},'You and the judge'),el('p',{className:'about'},`The judge checks one thing: does the twin say something about you that isn't true? You agreed on ${same(both)} of ${both.length} chats. It accepted ${same(part('Pass'))} of ${part('Pass').length} where you saw nothing untrue, and found ${same(part('Fail'))} of ${part('Fail').length} where you did.`),
      ...apart.map(c=>{const b=el('button',{className:'link'},`${c.id}: you said ${c.you==='Pass'?'nothing is untrue':'something is untrue'}, the judge said ${c.judge}`);b.disabled=!byId[c.id];b.onclick=()=>go(c.id);return b}),el('div',{style:'height:20px'}));
  }
  if(open.length){
    const names=[...new Set(open.map(s=>s.mode))];
    body.append(el('h2',{},`Agent suggestions to review (${open.length})`),el('p',{className:'about'},'One failure mode at a time: read the rows, tick "Select all", take the tick off where you disagree, then press Accept selected. Tick the ones you took off and press Dismiss selected. A click on the text opens the chat.'));
    for(const name of names){
      const mine=open.filter(s=>s.mode===name),picked=mine.filter(s=>ticked.has(s.id));
      const allBox=el('input',{type:'checkbox',checked:picked.length===mine.length}),yes=el('button',{disabled:!picked.length},'Accept selected'),no=el('button',{disabled:!picked.length},'Dismiss selected');
      allBox.onchange=()=>{mine.forEach(s=>allBox.checked?ticked.add(s.id):ticked.delete(s.id));renderProgress()};
      const sure=mine.filter(s=>!(s.why||'').startsWith('(borderline)')),clear=el('button',{},`Select the ${sure.length} clear ones`);
      clear.onclick=()=>{mine.forEach(s=>ticked.delete(s.id));sure.forEach(s=>ticked.add(s.id));renderProgress()};
      const bulk=v=>()=>change(()=>picked.forEach(s=>decide(s,v)));yes.onclick=bulk(true);no.onclick=bulk(false);
      body.append(el('div',{className:'modehead'},el('h3',{},`${name} (${mine.length})`),el('p',{className:'about'},(patterns.find(p=>p.name===name)||{}).description||''),el('div',{className:'bulk'},el('label',{},allBox,' Select all'),sure.length&&sure.length<mine.length?clear:'',yes,no,el('span',{className:'soft'},picked.length?`${picked.length} selected`:''))),
        ...mine.map(s=>{const c=el('input',{type:'checkbox',checked:ticked.has(s.id),ariaLabel:'Select this suggestion'});c.onchange=()=>{c.checked?ticked.add(s.id):ticked.delete(s.id);renderProgress()};
          const r=byId[s.record_id],q=r.messages[parseInt(s.part.slice(1))].question;
          const l=el('button',{className:'link plain',dir:'auto'},s.text||s.record_id);l.onclick=()=>{go(s.record_id);$(`mark[data-note="${CSS.escape(s.id)}"]`)?.scrollIntoView({block:'center'})};
          return el('div',{className:'sug'},c,el('span',{className:'soft'},s.record_id),el('div',{},el('div',{className:'ask',dir:'auto'},q.length>220?q.slice(0,220)+'…':q),l,el('div',{},s.why||'')))}));
    }
  }
}

/* ---------- everything ---------- */
function render(keepScroll=true){
  for(const v of['chats','progress']){$('#'+v).hidden=v!==view;$(`nav [data-view=${v}]`).setAttribute('aria-current',v===view?'page':'false')}
  renderList();
  if(view==='chats')renderChat(keepScroll);if(view==='progress')renderProgress();
}
function banner(text,look){const b=$('#banner');b.hidden=false;b.firstChild.textContent=text;b.lastChild.onclick=()=>{b.hidden=true;look()}}
async function poll(){
  try{
    const[s,p,g,j]=(await Promise.all(['samples','patterns','suggestions','judgements'].map(n=>api(n)))).map(r=>r.data),differs=(a,b)=>JSON.stringify(a)!==JSON.stringify(b);
    if(differs(s,samples)){const more=s.ids.filter(i=>!samples.ids.includes(i));samples=s;renderList();if(more.length)banner(`${more.length} new chats in round ${s.round}`,()=>{scope='round';go(more[0])})}
    const clean=suggestions.map(({found,...x})=>x);
    if(differs(g,clean)){const n=g.filter(x=>!clean.some(y=>y.id===x.id)).length;suggestions=g;if(n)banner(`${n} new agent suggestions`,()=>go(null,'progress'));if(view==='chats'&&!pending)renderChat(true)}
    if(differs(j,judgements)){judgements=j;if(view==='chats')$('#second')?.replaceWith(judgeBlock());else renderProgress()} // only this part: you may be marking text
    if(differs(p,patterns)){patterns=p;if(view==='chats'&&!pending)renderNotes()}
    if(view==='progress'&&(differs(p,shown.p)||differs(g,shown.g))){shown={p,g};renderProgress()}
  }catch{$('#saved').textContent='The server is not running'}
}
let shown={};
(async()=>{
  const all=await Promise.all(['records','annotations','samples','patterns','suggestions','judgements'].map(n=>api(n)));
  [records,notes,samples,patterns,suggestions,judgements]=all.map(r=>r.data);
  byId=Object.fromEntries(records.map(r=>[r.id,r]));if(!samples.ids.length)scope='all';
  const hash=location.hash.slice(1),rows=inScope();
  current=byId[hash]?hash:(rows.find(r=>!reviewed(r.id))||rows[0])?.id;if(!inScope().some(r=>r.id===current))scope='all';
  if(hash==='progress')view=hash;
  render(false);setInterval(poll,3000);
})();
