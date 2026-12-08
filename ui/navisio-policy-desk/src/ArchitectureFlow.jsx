import React, {useEffect, useId, useState} from 'react';
import './architecture-flow.css';

// Each stage name matches the event emitted by the live pipeline.
const nodes = [
  ['Request context', 'Question + context', 360, 28],
  ['Safety gate', 'Safety gate', 360, 91],
  ['Router', 'Router', 155, 154],
  ['Scope refusal', 'Scope refusal', 80, 232],
  ['Quick reply', 'Quick reply', 252, 232],
  ['Knowledge base retrieval', 'Lightweight RAG', 449, 232],
  ['Agentic runner', 'Agentic · stub', 637, 232],
  ['Answer writer', 'Answer writer', 449, 314],
  ['Clarification', 'Clarification', 637, 394],
  ['Verification', 'Verification · stub', 252, 394],
  ['Response prepared', 'Response prepared', 360, 486],
  ['Dispatcher', 'Dispatcher', 360, 154],
];
const edges = [
  [0,1,'M360 46V69'], [1,2,'M360 109V120H155V132'], [2,11,'M229 154H282'],
  [1,10,'M286 91H3V486H282'], [11,3,'M360 172V189H80V210'],
  [11,4,'M360 172V189H252V210'], [11,5,'M360 172V189H449V210'],
  [11,6,'M360 172V189H637V210'], [3,10,'M80 250V451H360V464'],
  [4,9,'M252 250V372'], [5,7,'M449 250V292'],
  [5,8,'M523 232H542V360H637V372'], [7,8,'M523 314H637V372'],
  [7,9,'M375 314H280V372'], [6,9,'M637 250V266H309V394H331'],
  [8,10,'M637 412V451H360V464'], [9,10,'M252 412V451H360V464'],
];

const palette = ['#bfd8e1','#efb4b1','#bfc9fc','#f7c7a6','#f4b9d1','#b7dfc0','#d3c4f2','#aee0cd','#b9d9f6','#afe3e8','#c5e7b6','#c5c2ee'];
const descriptions = [
  'Combine the incoming question with the conversation context.',
  'Check whether the question can proceed.',
  'Predict scope, feature and complexity probabilities.',
  'Return a scope-specific refusal.', 'Select a conversational reply template.',
  'Retrieve relevant passages from private documents and the policy knowledge base.',
  'The agentic runner currently returns a placeholder.',
  'Compose an answer from the retrieved evidence using the configured writer.',
  'Request more context or report that the clarification limit was reached.',
  'The current verifier passes the answer through without checking its evidence.',
  'Prepare the response for the broker.',
  'Apply the routing rule and confidence threshold.',
];
const examples = {
  'Lightweight RAG':[0,1,2,11,5,7,9,10], 'Quick reply':[0,1,2,11,4,9,10],
  'Out of scope':[0,1,2,11,3,10], 'Agentic stub':[0,1,2,11,6,9,10],
  'Clarification':[0,1,2,11,5,8,10], 'Safety block':[0,1,10],
};
const intervalMs = 1000;

const demoNodes = {'Question received':0, 'Safety check':1, 'Decision model':2, Dispatcher:11,
  Retrieval:5, 'Agentic processing':6, Verification:9, 'Answer returned':10};
function stageNode(event, demo, route){
  if(demo && event.stage==='Response generation'){
    return ({quick:4, out_of_scope:3, safety:10})[route] ?? 7;
  }
  if(demo && event.stage in demoNodes)return demoNodes[event.stage];
  return nodes.findIndex(([stage])=>stage===event.stage);
}

function Player({events, example, demo, route, motion}){
  const [index, setIndex]=useState(motion?0:events.length-1);
  const [playing,setPlaying]=useState(motion&&events.length>1);
  const marker=useId().replace(/:/g,'');
  const [inspected,setInspected]=useState(null);
  const inspectedIndex=events.findIndex(e=>stageNode(e,demo,route)===inspected);
  const current=events[index];
  const info=inspected===null?current:events[inspectedIndex];
  const captionStage=inspected===null?current?.stage:nodes[inspected][0];
  useEffect(()=>{
    if(!playing)return;
    if(index>=events.length-1||!motion){setPlaying(false);return;}
    const timer=setTimeout(()=>setIndex(index+1),intervalMs);
    return ()=>clearTimeout(timer);
  },[playing,index,events.length,motion]);
  const stages=events.map(e=>stageNode(e,demo,route));
  // Demo events have their own vocabulary. Keep their original order and labels.
  const seen=stages.slice(0,index+1);
  const reached=new Set(seen);
  const traversed=new Set(seen.slice(1).map((id,i)=>seen[i]+'-'+id));
  const active=stages[index];
  const color=palette[active]||'#b7dfc0';
  function seek(i){setPlaying(false);setIndex(i);}
  function toggle(){
    if(playing){setPlaying(false);return;}
    if(index>=events.length-1)setIndex(0);
    setPlaying(true);
  }
  return <div className="qa-player" style={{'--route-color':color}}>
    <div className="qa-board">
      <svg viewBox="-12 -4 748 520" role="group" aria-label="Question routing diagram">
        <defs>{['idle','used'].map(k=><marker key={k} id={marker+k} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M0 0L10 5L0 10Z" fill={k==='used'?color:'#829f9f'}/></marker>)}</defs>
        {[false,true].map(layer=>edges.map(([a,b,d])=>{
          const used=traversed.has(a+'-'+b);
          if(layer!==used)return null;
          return <path key={a+'-'+b} className={used?'qa-edge used':'qa-edge'} d={d} markerEnd={'url(#'+marker+(used?'used':'idle')+')'}/>;
        }))}
        {playing&&motion&&edges.filter(([a,b])=>a===active&&b===stages[index+1]).map(([a,b,d])=>
          <circle key={index+'-'+a+'-'+b} className="qa-packet" r="5"><animateMotion dur={intervalMs+'ms'} path={d} fill="freeze"/></circle>)}
        {nodes.map(([stage,label,x,y],i)=><g key={stage} role="button" tabIndex="0" aria-label={'Inspect '+label}
          onMouseEnter={()=>setInspected(i)} onMouseLeave={()=>setInspected(null)}
          onFocus={()=>setInspected(i)} onBlur={()=>setInspected(null)}
          onClick={()=>{const n=stages.indexOf(i);if(n>=0)seek(n);setInspected(i);}}
          onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();const n=stages.indexOf(i);if(n>=0)seek(n);}}}
          transform={'translate('+x+' '+y+')'} className={'qa-node'+(reached.has(i)?' visited':'')+(active===i?' current':'')} style={{'--ink':palette[i]}}>
          <rect x="-74" y="-18" width="148" height="36" rx="8"/><text y="5" textAnchor="middle">{label}</text>
        </g>)}
      </svg>
    </div>
    {current?<><div className="qa-controls">
      {motion&&<button type="button" onClick={toggle}>{playing?'Pause':index===events.length-1?'Replay':'Play'}</button>}
      <button type="button" disabled={index===0} onClick={()=>seek(index-1)}>Back</button>
      <button type="button" disabled={index===events.length-1} onClick={()=>seek(index+1)}>Next</button>
      <span>{index+1} / {events.length}</span>
    </div>
    <div className="qa-caption"><small>{example?'Example route':demo?'Demo trace':'Recorded trace'}</small>
      <strong>{captionStage}</strong><span>{[info?.state,Number.isFinite(info?.durationMs)&&info.durationMs+' ms'].filter(Boolean).join(' · ')}</span>
      {info?.detail&&<p>{info.detail}</p>}
      {!info&&<p>No event for this stage in the selected path.</p>}
      {Number.isInteger(info?.attachmentCount)&&<p>{info.attachmentCount===0?'Question only':'Question with '+info.attachmentCount+' attached PDF'+(info.attachmentCount===1?'':'s')}</p>}
      {info?.model&&<p>Router model · {info.model}</p>}
      {info?.headProbabilities&&Object.entries(info.headProbabilities).map(([head,scores])=>
        <div key={head}><b>{head.replaceAll('_',' ')}</b> · {Object.entries(scores).sort((a,b)=>b[1]-a[1]).map(([label,p])=>label+' '+(p*100).toFixed(1)+'%').join(' · ')}</div>)}
      {info?.rule&&<><p><b>Rule</b> · {info.rule}</p><p><b>Selected route</b> · {info.route}</p>
        <p>Router confidence D · {info.confidence.toFixed(4)}　 Threshold τ · {info.threshold==null?'off':info.threshold}</p></>}
    </div>
    {!example&&<details><summary>All recorded stages</summary><ol>{events.map((e,i)=><li key={i}><button type="button" onClick={()=>seek(i)}>{e.stage}</button> {e.state} {Number.isFinite(e.durationMs)&&' · '+e.durationMs+' ms'}</li>)}</ol></details>}
    </>:<p>The backend returned no stage events for this question.</p>}
  </div>;
}

export default function ArchitectureFlow({messages,mode}){
  const runs=messages.flatMap((m,i)=>{
    if(m.role==='assistant')return [{id:i,question:messages[i-1]?.text,events:m.trace||[],route:m.route}];
    if(m.failedTrace)return [{id:i,question:m.text,events:m.failedTrace}];
    return [];
  });
  const [choice,setChoice]=useState('auto');
  const [route,setRoute]=useState('Lightweight RAG');
  const [motion,setMotion]=useState(()=>!window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  useEffect(()=>{
    const mq=window.matchMedia('(prefers-reduced-motion: reduce)');
    const update=()=>setMotion(!mq.matches);
    mq.addEventListener('change',update);
    return ()=>mq.removeEventListener('change',update);
  },[]);
  const run=choice==='auto'?runs.at(-1):runs.find(r=>String(r.id)===choice);
  const events=run?run.events:examples[route].map(i=>({stage:nodes[i][0],detail:descriptions[i]}));
  return <section className="qa-view">
    <label>View <select value={choice} onChange={e=>setChoice(e.target.value)}>
      <option value="auto">{runs.length?'Latest question':'Architecture overview'}</option>
      {runs.length>0&&<option value="example">Explore example routes</option>}
      {runs.map(r=><option key={r.id} value={r.id}>{r.question}</option>)}
    </select></label>
    {run?<h2>{run.question}</h2>:<div className="qa-routes" role="group" aria-label="Example routes">{Object.keys(examples).map(name=><button type="button" key={name} aria-pressed={name===route} onClick={()=>setRoute(name)}>{name}</button>)}</div>}
    <Player key={(run?'run-'+run.id:route)+'-'+events.length+'-'+motion} events={events} example={!run} demo={Boolean(run)&&mode==='demo'} route={run?.route} motion={motion}/>
  </section>;
}
