const el = id => document.getElementById(id);
let job, timer, pending, stream, lastMail, awaitingMail;
function watch(id){
  if(!window.EventSource) return refresh(id);
  stream=new EventSource("/events/"+id);
  stream.addEventListener("progress",event=>{
    const data=JSON.parse(event.data);
    if(id!==job) return;
    if(["ready","failed"].includes(data.state)) stream.close();
    refresh(id,data);
  });
  stream.onerror=()=>{stream.close(); if(id===job) refresh(id);};
}
async function request(path, payload) {
  const res = await fetch(path, payload ? {
    method:'POST', headers:{'Content-Type':'application/json','X-DropRead':'demo'},
    body:JSON.stringify(payload)
  } : {});
  if (!res.ok) throw Error('Request failed');
  return res.json();
}
function problem(){
  el('status').textContent='Request failed. Check the local services and try again.';
  el('generate').disabled=false;
}
async function refresh(id,eventData){
  try {
    const data=eventData || await request('/jobs/'+id);
    if (id!==job) return;
    const done=data.state==='ready';
    el('status').textContent=data.step+' · Attempt '+data.tries;
    el('generate').disabled=!done && data.state!=='failed';
    el('result').hidden=!done;
    if(done){
      el('content').textContent=data.content;
      el('subscribe').hidden=!!data.due;
      el('due').hidden=!data.due;
      el('next').textContent=data.due?'Next run · '+new Date(data.due).toLocaleString():'';
      if(data.mail && data.mail.id!==lastMail){lastMail=data.mail.id;awaitingMail=false;}
      if(data.mail) el('mail').textContent=data.mail.outcome+' · To '+data.mail.to+'\n\n'+data.mail.body;
    }
    if(!eventData && data.state!=='failed' && (!done || awaitingMail)) timer=setTimeout(()=>refresh(id),400);
  } catch {problem();}
}
document.querySelector('form').onsubmit=async event=>{
  event.preventDefault();
  clearTimeout(timer);
  stream?.close();
  awaitingMail=false;
  lastMail=null;
  job=null;
  el('generate').disabled=true;
  el('result').hidden=true;
  el('mail').textContent='No captured message for this briefing.';
  el('status').textContent='Gathering sample sources…';
  const topic=el('topic').value.trim(), fail=el('fail').checked;
  if (!pending || pending.topic!==topic || pending.fail!==fail) pending={topic,fail,key:crypto.randomUUID()};
  try{
    job=(await request('/jobs',pending)).id;
    pending=null;
    el('title').textContent=topic;
    watch(job);
  }catch{problem();}
};
for(const action of ['subscribe','due']) el(action).onclick=async()=>{
  clearTimeout(timer);
  const id=job;
  el(action).disabled=true;
  try{
    await request('/jobs/'+id+'/'+action,{});
    if(id===job){awaitingMail=action==='due';refresh(id);}
  }catch{problem();}
  finally{el(action).disabled=false;}
};
