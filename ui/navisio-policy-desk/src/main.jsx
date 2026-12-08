import React,{useEffect,useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {createClient} from './client.js';
import {deleteLocal,listLocal,saveLocal} from './library.js';
import {demoAnswer} from '../server/demo.mjs';
import ArchitectureFlow from './ArchitectureFlow.jsx';
import './style.css';

const client=createClient(()=>window.navisioHost?.getAccessToken?.());
const examples=['Does a gradual leak qualify for cover?','What is the delayed baggage allowance?'];
const labels={answered:'Answer',clarification:'Clarification needed',review:'Broker review needed',refused:'Request declined',unanswered:'Insufficient evidence'};
const fresh=()=>({id:crypto.randomUUID(),messages:[]});
function Evidence({sources}){
  if(!sources?.length)return null;
  return <section className="evidence"><h3>Retrieved passages</h3>{sources.map((s,i)=><details key={i}>
    <summary><b>{s.title||s.documentTitle||(s.section||s.page?'Document reference':'§ '+(s.sectionId||s.chunkId||''))}</b><span>{[s.page&&'p. '+s.page,s.section||s.heading].filter(Boolean).join(' · ')||'View reference'}</span></summary>
    {s.excerpt?<blockquote>{s.excerpt}</blockquote>:<p>The backend supplied a reference without an excerpt.</p>}
    <small>Reference · {s.chunkId||s.sectionId}</small>
  </details>)}</section>;
}
const routeBranches = [
  ["Quick reply", "Quick reply"], ["Scope refusal", "Out of scope"],
  ["Knowledge base retrieval", "Lightweight RAG"], ["Agentic runner", "Agentic stub"],
];

function RequestFlow({events}){
  const [selected, setSelected] = useState(null);
  const index = selected ?? events.length - 1;
  const detail = events[index];
  const ran = new Set(events.map(event => event.stage));
  return <div className="request-flow">
    <ol aria-label="Executed stages">{events.map((event,i)=><li key={i}>
      <button type="button" aria-pressed={i===index} onClick={()=>setSelected(i)}>
        <span>{event.stage}</span><small>{event.state}</small>
      </button>
      {event.stage==='Orchestrator and dispatcher'&&<div className="flow-routes" aria-label="Dispatcher routes">
        {routeBranches.map(([stage,label])=><span key={stage} className={ran.has(stage)?'taken':''}>
          {ran.has(stage)?'✓ ':''}{label}
        </span>)}
      </div>}
    </li>)}</ol>
    <div className="flow-caption" aria-live="polite">
      <strong>{detail.stage}</strong> · {detail.state}
      {Number.isFinite(detail.durationMs)&&<> · {detail.durationMs} ms</>}
      {detail.detail&&<p>{detail.detail}</p>}
    </div>
  </div>;
}

function Trace({answer}){
  const events=Array.isArray(answer.trace)?answer.trace:[];
  return <details className="trace">
    <summary>Request path{events.length>0&&<small> · {events.length} stages</small>}</summary>
    {events.length>0?<RequestFlow events={events}/>:<p>Stage events unavailable. {answer.route&&<>Reported route: {answer.route}. Verification: {answer.verification}.</>}</p>}
  </details>;
}
function App(){
 const [thread,setThread]=useState(fresh),[view,setView]=useState('Chat'),[mode,setMode]=useState(''),[docs,setDocs]=useState([]),[draft,setDraft]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[attached,setAttached]=useState([]),[attempt,reload]=useState(0),[policies,setPolicies]=useState([]),[policy,setPolicy]=useState('');
 const file=useRef(null),libFile=useRef(null),log=useRef(null),lock=useRef(false),retry=useRef(null);
 const messages=thread.messages;
 const title=messages.find(m=>m.role==='user')?.text||'New conversation';
 const pending=messages.at(-1)?.status==='clarification'; // the assistant asked for more context: a reply is text and/or a PDF
 const reply=draft.trim()||(pending&&attached.length?'Ho aggiunto il documento «'+attached.map(d=>d.title).join('», «')+'».':'');
 useEffect(()=>{let active=true;setError('');
   (async()=>{const {mode:m}=await client.config();const items=m==='demo'?await listLocal():(await client.library()).documents;
     if(!Array.isArray(items))throw Error('The library service returned an invalid response.');
     const list=(await client.policies().catch(()=>({policies:[]}))).policies;
     if(active){setMode(m);setDocs(items);setPolicies(Array.isArray(list)?list:[]);}
   })().catch(e=>{if(active)setError(e.message);});return()=>{active=false;};
 },[attempt]);
 useEffect(()=>{if(log.current)log.current.scrollTop=log.current.scrollHeight;},[messages,busy,view]);
 function reset(){setThread(fresh());setView('Chat');setDraft('');setAttached([]);setError('');retry.current=null;}
 async function attach(files,track=true){
   if(lock.current)return;lock.current=true;setBusy(true);setError('');
   try{for(const f of files){
     if(!/\.pdf$/i.test(f.name)||f.size>10*1024*1024)throw Error('Choose a PDF up to 10 MB.');
     const d=mode==='demo'?await saveLocal(f):await client.upload(f);
     if(!d?.id||!d.title)throw Error('The library did not return a document ID and title.');
     setDocs(prev=>[d,...prev.filter(x=>x.id!==d.id)]);if(track)setAttached(prev=>[...prev,d]);
   }}catch(e){setError(e.message);}finally{lock.current=false;setBusy(false);if(file.current)file.current.value='';}
 }
 async function remove(d){
   if(lock.current)return;lock.current=true;setBusy(true);setError('');
   try{if(mode==='demo')await deleteLocal(d.id);else await client.remove(d.id);
     setDocs(prev=>prev.filter(x=>x.id!==d.id));setAttached(prev=>prev.filter(x=>x.id!==d.id));
   }catch(e){setError(e.message);}finally{lock.current=false;setBusy(false);}
 }
 async function ask(question,resume=false){
   if(lock.current||!question.trim())return;
   const body=resume?retry.current:{requestId:crypto.randomUUID(),conversationId:thread.id,policyId:policy,question:question.trim(),attachmentIds:attached.map(d=>d.id),history:messages.slice(-40).map(({role,text,status,sources})=>({role,text,status,sources}))};
   if(!body)return;lock.current=true;setBusy(true);setError('');retry.current=body;
   if(!resume){setThread(t=>({...t,messages:[...t.messages,{role:'user',text:body.question}]}));setDraft('');setAttached([]);}
   const start=performance.now();
   try{const a=mode==='demo'&&docs.length?demoAnswer(body,docs):await client.ask(body);
     const elapsed=performance.now()-start;
     setThread(t=>({...t,messages:[...t.messages.map(m=>m.failedTrace?{...m,failedTrace:undefined}:m),{...a,role:'assistant',text:a.answer,elapsed,at:new Date().toISOString()}]}));retry.current=null;
   }catch(e){
     setError(e.message);
     setThread(t=>({...t,messages:t.messages.map((m,i)=>i===t.messages.length-1?{...m,failedTrace:e.trace||[]}:m)}));
   }finally{lock.current=false;setBusy(false);}
 }
 return <div className="shell"><aside><div className="brand"><i>N</i> navisio</div><small className="group">Broker workspace</small><button className="new" disabled={busy||!mode} onClick={reset}>＋ New conversation</button><nav>{['Chat','Private library','Public library','Question flow'].map(v=><button key={v} aria-current={view===v?'page':undefined} onClick={()=>setView(v)}>{v}{v==='Private library'&&<small>{docs.length}</small>}</button>)}</nav><small className="sidefoot">Policy Desk · Team CHAOS</small></aside>
 <main><header><span>Policy Desk &nbsp; / &nbsp; {view}</span><small>{mode==='demo'?'Demo workspace':mode?'Connected workspace':'Connecting…'}</small></header>
 {error&&<div role="alert">{error} {!mode?<button onClick={()=>reload(v=>v+1)}>Retry connection</button>:retry.current?<button disabled={busy} onClick={()=>ask(retry.current.question,true)}>Retry answer</button>:null}</div>}
 {view==='Chat'?<><div className="scroll" ref={log}><div className="column">
 {!messages.length?<div className="welcome"><span className="eyebrow">Broker assistant</span><h1>What would you like to clarify?</h1><p>Ask a question to find the relevant wording across your documents.</p>{mode==='demo'&&<div className="suggest">{examples.map(q=><button disabled={busy} key={q} onClick={()=>ask(q)}>{q}</button>)}</div>}</div>:<h1 className="topic">{title}</h1>}
 {messages.map((m,i)=>m.role==='user'?<article className="question" key={i}><small>You</small><p>{m.text}</p>{m.failedTrace&&<Trace answer={{trace:m.failedTrace}}/>}</article>:<article className="answer" key={i}><small className="eyebrow">{labels[m.status]||'Answer'}</small><p>{m.text}</p>{m.status==='clarification'&&i===messages.length-1&&<button type="button" disabled={busy||!mode} onClick={()=>file.current.click()}>Aggiungi PDF</button>}<Evidence sources={m.sources}/><Trace answer={m}/><footer><time dateTime={m.at}>{new Date(m.at).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'})}</time> · Response time {m.elapsed<6?'<': ''}{m.elapsed<6?'0.0001':(m.elapsed/60000).toFixed(4)} min</footer></article>)}
 {busy&&<p role="status">Working…</p>}</div></div><div className="bottom"><form className="composer" onSubmit={e=>{e.preventDefault();ask(reply);}}>
 {policy&&<small>Searching only in · {policies.find(p=>p.id===policy)?.title||policy} <button type="button" onClick={()=>setPolicy('')} aria-label="Search all policies">×</button></small>}
 {attached.length>0&&<small>Added to private library · {attached.map(d=>d.title).join(', ')}</small>}
 <input ref={file} type="file" accept=".pdf,application/pdf" multiple hidden onChange={e=>attach(Array.from(e.target.files))}/>
 <div><button type="button" disabled={busy||!mode} onClick={()=>file.current.click()} aria-label="Attach documents">＋</button><input aria-label="Question" placeholder={pending?'Add details or attach a PDF…':'Ask a question about your documents…'} value={draft} maxLength={3000} onChange={e=>setDraft(e.target.value)}/><button className="send" disabled={busy||!mode||!!retry.current||!reply}>{pending?'Reply':'Ask'}</button></div></form></div></>:
 <div className="scroll"><div className="column panel"><h1>{view}</h1>{view==='Private library'?<><p>{mode==='demo'?'Demo documents are saved in this browser.':'Documents you add are saved to your private library and searched in every conversation.'}</p><input ref={libFile} type="file" accept=".pdf,application/pdf" multiple hidden onChange={e=>{attach(Array.from(e.target.files),false);e.target.value='';}}/><button type="button" disabled={busy||!mode} onClick={()=>libFile.current.click()}>＋ Add PDF</button>{busy&&<p role="status">Working…</p>}{!docs.length?<p>No documents yet. Add a PDF here or with ＋ in the chat.</p>:docs.map(d=><div className="row" key={d.id}><strong>{d.title}</strong><small>{[d.pages&&d.pages+' pages',(d.passages??d.chunks?.length)&&(d.passages??d.chunks.length)+' passages'].filter(Boolean).join(' · ')||'Private document'}</small><button type="button" disabled={busy} onClick={()=>remove(d)} aria-label={'Delete '+d.title}>Delete</button></div>)}</>:view==='Public library'?<><p>Policies available to everyone. Choose one to limit your questions to it.</p>{!policies.length?<p>No policies available.</p>:policies.map(p=><div className="row" key={p.id}><strong>{p.title}</strong><small>{[p.edition,p.pages&&p.pages+' pages'].filter(Boolean).join(' · ')}</small><button type="button" disabled={policy===p.id} onClick={()=>{setPolicy(p.id);setView('Chat');}}>{policy===p.id?'In use':'Use this policy'}</button></div>)}</>:<ArchitectureFlow key={thread.id} messages={messages} mode={mode}/>}</div></div>}</main></div>;
}
createRoot(document.getElementById('root')).render(<App/>);
