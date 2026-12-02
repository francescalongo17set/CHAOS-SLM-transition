import React,{useEffect,useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {createClient} from './client.js';
import './style.css';

const client=createClient(()=>window.navisioHost?.getAccessToken?.());
const prompts=['Does this cover water damage to walls?','What about repairing the pipe?','Compare the wording with the schedule.'];
const statuses={answered:'Answer',clarification:'Clarification needed',review:'Broker review needed',refused:'Outside scope',unanswered:'Insufficient evidence'};
const routeNames={quick:'Quick reply',out_of_scope:'Scope redirect',lightweight:'Lightweight retrieval',agentic:'Complex question',safety:'Safety check'};
function Icon({type}){
 const paths={book:'M3 4h7l2 2 2-2h7v15h-7l-2 2-2-2H3z M12 6v14',stack:'M3 8l9-5 9 5-9 5z M3 12l9 5 9-5 M3 16l9 5 9-5',spark:'M12 3l2.2 6.8L21 12l-6.8 2.2L12 21l-2.2-6.8L3 12l6.8-2.2z',send:'M3 11l17-7-6 17-3-7z M11 14l9-10',trace:'M4 17v-6 M10 17V5 M16 17v-8 M22 17v-4'};
 return <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round"><path d={paths[type]}/></svg>;
}
function Documents({policy,selection,select}){
 const doc=policy.documents.find(x=>x.id===selection.doc)||policy.documents[0];
 useEffect(()=>{if(selection.section)document.getElementById('selected-clause')?.focus();},[selection]);
 return <section className="card"><div className="bar"><span className="square"><Icon type="book"/></span><strong>Document reader</strong><small>{policy.documents.length} on file</small></div>
 {policy.documents.length>1&&<select aria-label="Document" value={doc.id} onChange={e=>select({doc:e.target.value})}>{policy.documents.map(d=><option key={d.id} value={d.id}>{d.title}</option>)}</select>}
 {doc?<article className="paper"><div className="overline">{doc.title}</div><h2>{doc.title==='Policy wording'&&policy.id==='HP-2048'?'Escape of water':doc.title}</h2><p className="muted">{policy.title} · Edition {policy.edition}</p><hr/>{doc.sections.map(s=><section className={'clause '+(s.id===selection.section?'selected':'')} id={s.id===selection.section?'selected-clause':undefined} tabIndex={-1} key={s.id}><span>{s.id}</span><div><h3>{s.title}</h3><p>{s.text}</p></div></section>)}<footer>{policy.id}<span>Page {doc.page}</span></footer></article>:<p className="inset">No document available for this policy.</p>}</section>;
}
function Conversation({policy,mode,select,view,setView}){
 const [messages,setMessages]=useState([]),[draft,setDraft]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const thread=useRef(crypto.randomUUID()),pending=useRef(null),log=useRef(null),lock=useRef(false);
 useEffect(()=>{if(log.current)log.current.scrollTop=log.current.scrollHeight;},[messages,busy,view]);
 async function ask(question,retry=false){
   if(lock.current||!question.trim())return;
   const payload=retry?pending.current:{policyId:policy.id,edition:policy.edition,conversationId:thread.current,requestId:crypto.randomUUID(),question:question.trim(),history:messages.slice(-40)};
   if(!payload)return;
   lock.current=true;pending.current=payload;setError('');setBusy(true);setDraft('');
   if(!retry)setMessages(m=>[...m,{role:'user',text:payload.question}]);
   try{const a=await client.ask(payload);setMessages(m=>[...m,{role:'assistant',text:a.answer,status:a.status,route:a.route,verification:a.verification,sources:a.sources}]);pending.current=null;}
   catch(e){setError(e.message);}finally{lock.current=false;setBusy(false);}
 }
 function restart(){thread.current=crypto.randomUUID();pending.current=null;setMessages([]);setError('');setDraft('');}
 const answers=messages.filter(m=>m.role==='assistant');
 return <section className={'desk '+(!messages.length?'empty':'')} hidden={view==='Policy documents'}>
 {view==='Conversation'?<><div className="deskhead"><div className="overline">Broker assistant</div><h1>{messages.length?'Policy conversation':'What would you like to clarify?'}</h1><p>{policy.title} · {policy.id} · Edition {policy.edition}</p></div><div className="chatbody"><div className="log" ref={log} role="log" aria-live="polite">{messages.map((m,i)=><div key={i} className={'message '+m.role}><div className="label">{m.role==='user'?'You':m.route==='safety'?'Request declined':statuses[m.status]}</div><p>{m.text}</p>{m.sources?.map(s=>{const d=policy.documents.find(d=>d.id===s.documentId);return d?.sections.some(c=>c.id===s.sectionId)?<button className="ref" key={s.documentId+s.sectionId} onClick={()=>select({doc:d.id,section:s.sectionId})}>§ {s.sectionId} · p. {d.page}</button>:<small key={s.documentId+s.sectionId}>Source unavailable · {s.sectionId}</small>;})}</div>)}{busy&&<p role="status">Checking policy wording…</p>}{error&&<div role="alert">{error} <button onClick={()=>ask(pending.current.question,true)}>Retry</button></div>}</div>
<form onSubmit={e=>{e.preventDefault();ask(draft);}}><input aria-label="Ask about this policy" value={draft} maxLength={3000} placeholder="Ask about cover, exclusions or policy wording…" onChange={e=>setDraft(e.target.value)}/><button aria-label="Send question" disabled={busy||Boolean(error)||!draft.trim()}><span>Ask</span> <Icon type="send"/></button></form> {mode==='demo'&&!busy&&!error&&messages.length<5&&<div className="prompts"><small>{messages.length?'Follow up':'Suggested questions'}</small>{(messages.length?prompts.slice(1):prompts).map(q=><button key={q} onClick={()=>ask(q)}>{q}</button>)}</div>}
 {messages.length>0&&<button className="quiet" disabled={busy} onClick={restart}>Start a new conversation</button>}</div></>:<div className="tracepage"><div className="overline">Broker assistant</div><h1>Request trace</h1>{!answers.length?<p>Ask a question to see its route, outcome and verification status.</p>:answers.map((a,i)=><div className="trace" key={i}><strong>{routeNames[a.route]}</strong><p>{statuses[a.status]} · {a.sources.length} sources</p><small>Verification · {a.verification.replaceAll('_',' ')}</small></div>)}</div>}</section>;
}
function App(){
 const [data,setData]=useState(null),[error,setError]=useState(''),[id,setId]=useState(''),[selection,select]=useState({}),[attempt,reload]=useState(0);
 useEffect(()=>{let active=true;setError('');Promise.all([client.config(),client.policies()]).then(([config,{policies}])=>{if(active){setData({config,policies});setId(policies[0]?.id||'');}}).catch(e=>{if(active)setError(e.message);});return()=>{active=false;};},[attempt]);
 const policy=data?.policies.find(p=>p.id===id);
 const [view,setView]=useState('Conversation'),[drawer,setDrawer]=useState(false);
 const dialog=useRef(null);
 useEffect(()=>{if(drawer)dialog.current?.showModal();else dialog.current?.close();},[drawer]);
 function inspect(target){select(target);setDrawer(true);}
 return <div className="shell"><aside><div className="brand"><span className="logo">N</span>navisio</div><div className="navlabel">Broker workspace</div><nav>{[['Conversation','spark'],['Policy documents','book'],['Request trace','trace']].map(([name,icon])=><button key={name} onClick={()=>setView(name)} aria-current={view===name?'page':undefined}><Icon type={icon}/>{name}</button>)}</nav>{policy&&<div className="activepolicy"><small>Active policy</small>{data.policies.length>1?<select aria-label="Active policy" value={id} onChange={e=>{setId(e.target.value);select({});setDrawer(false);}}>{data.policies.map(p=><option key={p.id} value={p.id}>{p.title} · {p.id}</option>)}</select>:<strong>{policy.title}</strong>}<small>{policy.id}</small></div>}<div className="sidefoot">{data?.config.mode==='demo'?'Team CHAOS · WP3 demo':'Policy desk'}</div></aside><main><div className="topline"><span>Policy desk &nbsp; / &nbsp; {view}</span><small>{data?.config.mode==='demo'?'Demo workspace':data?'Connected workspace':'Workspace'}</small></div>{error?<p role="alert">{error} <button onClick={()=>reload(v=>v+1)}>Retry connection</button></p>:!data?<p>Opening workspace…</p>:!policy?<p>No policies available for this account.</p>:<><Conversation key={policy.id} policy={policy} mode={data.config.mode} select={inspect} view={view} setView={setView}/>{view==='Policy documents'&&<div className="docpage"><Documents policy={policy} selection={selection} select={select}/></div>}<dialog ref={dialog} onClose={()=>setDrawer(false)} aria-label="Cited policy wording"><button className="close" onClick={()=>setDrawer(false)}>Close source</button>{drawer&&<Documents policy={policy} selection={selection} select={select}/>}</dialog>{data.config.mode==='demo'&&<small className="foot">Fictional policy wording · Simulated routing</small>}</>}</main></div>;
}
createRoot(document.getElementById('root')).render(<App/>);
