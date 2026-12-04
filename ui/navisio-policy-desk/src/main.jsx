import React,{useEffect,useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {createClient} from './client.js';
import {listLocal,saveLocal} from './library.js';
import {demoAnswer} from '../server/demo.mjs';
import './style.css';

const client=createClient(()=>window.navisioHost?.getAccessToken?.());
const examples=['Does a gradual leak qualify for cover?','What is the delayed baggage allowance?'];
const labels={answered:'Answer',clarification:'Clarification needed',review:'Broker review needed',refused:'Request declined',unanswered:'Insufficient evidence'};
const fresh=()=>({id:crypto.randomUUID(),messages:[]});
function Evidence({sources}){
  if(!sources?.length)return null;
  return <section className="evidence"><h3>Retrieved passages</h3>{sources.map((s,i)=><details key={i}>
    <summary><b>{s.documentTitle||'Document reference'}</b><span>{[s.heading,s.page&&'p. '+s.page].filter(Boolean).join(' · ')||'View reference'}</span></summary>
    {s.excerpt?<blockquote>{s.excerpt}</blockquote>:<p>The backend supplied a reference without an excerpt.</p>}
    <small>Reference · {s.chunkId||s.sectionId}</small>
  </details>)}</section>;
}
function Trace({answer}){
  return <details className="trace"><summary>Request path</summary>{answer.trace?.length?<ol>{answer.trace.map((e,i)=><li key={i}><strong>{e.stage}</strong> <small>{e.state}</small><p>{e.detail}</p></li>)}</ol>:<p>The backend reported route <b>{answer.route}</b> and verification <b>{answer.verification}</b>. Stage events were unavailable for this request.</p>}</details>;
}
function App(){
 const [thread,setThread]=useState(fresh),[view,setView]=useState('Chat'),[mode,setMode]=useState(''),[docs,setDocs]=useState([]),[draft,setDraft]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[attached,setAttached]=useState([]),[attempt,reload]=useState(0);
 const file=useRef(null),log=useRef(null),lock=useRef(false),retry=useRef(null);
 const messages=thread.messages;
 const title=messages.find(m=>m.role==='user')?.text||'New conversation';
 useEffect(()=>{let active=true;setError('');
   (async()=>{const {mode:m}=await client.config();const items=m==='demo'?await listLocal():(await client.library()).documents;
     if(!Array.isArray(items))throw Error('The library service returned an invalid response.');
     if(active){setMode(m);setDocs(items);}
   })().catch(e=>{if(active)setError(e.message);});return()=>{active=false;};
 },[attempt]);
 useEffect(()=>{if(log.current)log.current.scrollTop=log.current.scrollHeight;},[messages,busy,view]);
 function reset(){setThread(fresh());setView('Chat');setDraft('');setAttached([]);setError('');retry.current=null;}
 async function attach(files){
   if(lock.current)return;lock.current=true;setBusy(true);setError('');
   try{for(const f of files){
     if(!/\.(pdf|md|txt)$/i.test(f.name)||f.size>10*1024*1024)throw Error('Choose a PDF, TXT or Markdown file up to 10 MB.');
     const d=mode==='demo'?await saveLocal(f):await client.upload(f);
     if(!d?.id||!d.title)throw Error('The library did not return a document ID and title.');
     setDocs(prev=>[d,...prev.filter(x=>x.id!==d.id)]);setAttached(prev=>[...prev,d]);
   }}catch(e){setError(e.message);}finally{lock.current=false;setBusy(false);if(file.current)file.current.value='';}
 }
 async function ask(question,resume=false){
   if(lock.current||!question.trim())return;
   const body=resume?retry.current:{requestId:crypto.randomUUID(),conversationId:thread.id,question:question.trim(),attachmentIds:attached.map(d=>d.id),history:messages.slice(-40).map(({role,text,status,sources})=>({role,text,status,sources}))};
   if(!body)return;lock.current=true;setBusy(true);setError('');retry.current=body;
   if(!resume){setThread(t=>({...t,messages:[...t.messages,{role:'user',text:body.question}]}));setDraft('');setAttached([]);}
   const start=performance.now();
   try{const a=mode==='demo'&&docs.length?demoAnswer(body,docs):await client.ask(body);
     const elapsed=performance.now()-start;
     setThread(t=>({...t,messages:[...t.messages,{...a,role:'assistant',text:a.answer,elapsed,at:new Date().toISOString()}]}));retry.current=null;
   }catch(e){setError(e.message);}finally{lock.current=false;setBusy(false);}
 }
 return <div className="shell"><aside><div className="brand"><i>N</i> navisio</div><small className="group">Broker workspace</small><button className="new" disabled={busy||!mode} onClick={reset}>＋ New conversation</button><nav>{['Chat','Private library','Request trace'].map(v=><button key={v} aria-current={view===v?'page':undefined} onClick={()=>setView(v)}>{v}{v==='Private library'&&<small>{docs.length}</small>}</button>)}</nav><small className="sidefoot">Policy Desk · Team CHAOS</small></aside>
 <main><header><span>Policy Desk &nbsp; / &nbsp; {view}</span><small>{mode==='demo'?'Demo workspace':mode?'Connected workspace':'Connecting…'}</small></header>
 {error&&<div role="alert">{error} {!mode?<button onClick={()=>reload(v=>v+1)}>Retry connection</button>:retry.current?<button disabled={busy} onClick={()=>ask(retry.current.question,true)}>Retry answer</button>:null}</div>}
 {view==='Chat'?<><div className="scroll" ref={log}><div className="column">
 {!messages.length?<div className="welcome"><span className="eyebrow">Broker assistant</span><h1>What would you like to clarify?</h1><p>Ask a question to find the relevant wording across your documents.</p>{mode==='demo'&&<div className="suggest">{examples.map(q=><button disabled={busy} key={q} onClick={()=>ask(q)}>{q}</button>)}</div>}</div>:<h1 className="topic">{title}</h1>}
 {messages.map((m,i)=>m.role==='user'?<article className="question" key={i}><small>You</small><p>{m.text}</p></article>:<article className="answer" key={i}><small className="eyebrow">{labels[m.status]||'Answer'}</small><p>{m.text}</p><Evidence sources={m.sources}/><Trace answer={m}/><footer><time dateTime={m.at}>{new Date(m.at).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'})}</time> · Response time {m.elapsed<6?'<': ''}{m.elapsed<6?'0.0001':(m.elapsed/60000).toFixed(4)} min</footer></article>)}
 {busy&&<p role="status">Working…</p>}</div></div><div className="bottom"><form className="composer" onSubmit={e=>{e.preventDefault();ask(draft);}}>
 {attached.length>0&&<small>Added to private library · {attached.map(d=>d.title).join(', ')}</small>}
 <input ref={file} type="file" accept=".pdf,.md,.txt" multiple hidden onChange={e=>attach(Array.from(e.target.files))}/>
 <div><button type="button" disabled={busy||!mode} onClick={()=>file.current.click()} aria-label="Attach documents">＋</button><input aria-label="Question" placeholder="Ask a question about your documents…" value={draft} maxLength={3000} onChange={e=>setDraft(e.target.value)}/><button className="send" disabled={busy||!mode||!!retry.current||!draft.trim()}>Ask</button></div></form></div></>:
 <div className="scroll"><div className="column panel"><h1>{view}</h1>{view==='Private library'?<><p>{mode==='demo'?'Demo attachments are saved in this browser.':'Documents attached to your questions are saved to your private library.'}</p>{!docs.length?<p>No attachments yet. Use ＋ in the chat to add a document.</p>:docs.map(d=><div className="row" key={d.id}><strong>{d.title}</strong><small>{d.chunks?.length?d.chunks.length+' passages':'Private document'}</small></div>)}</>:messages.some(m=>m.role==='assistant')?messages.map((m,i)=>m.role==='assistant'&&<section className="row" key={i}><strong>{messages[i-1]?.text}</strong><Trace answer={m}/></section>):<p>Ask a question to see its processing path.</p>}</div></div>}</main></div>;
}
createRoot(document.getElementById('root')).render(<App/>);
