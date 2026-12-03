export const policy = {
  id: 'HP-2048', title: 'Home protection', edition: '2026.1',
  documents: [{id:'wording',title:'Policy wording',page:8,sections:[
    {id:'4.1',title:'Resulting damage',text:'We cover sudden and accidental water damage to the insured building caused by water escaping from a fixed internal pipe.'},
    {id:'4.2',title:'Repair of the pipe',text:'Repair or replacement of the failed pipe is excluded unless the policy schedule lists the Pipe Repair extension.'},
    {id:'4.3',title:'Gradual leakage',text:'Damage caused by gradual seepage or a leak developing over time is excluded.'}]}]
};
export const routes=['quick','out_of_scope','lightweight','agentic','safety'];
export const states=['answered','clarification','review','refused','unanswered'];
export function validateAnswer(a){
  return a && states.includes(a.status) && routes.includes(a.route) && typeof a.answer==='string' && a.answer.trim() &&
    ['unavailable','pending','passed','failed','not_applicable'].includes(a.verification) &&
    Array.isArray(a.sources) && a.sources.every(s=>typeof s.documentId==='string' && typeof s.sectionId==='string');
}
export function demoAnswer({question,history}){
  const q=question.trim().toLowerCase();
  function reply(route,status,answer,sections=[]){
    return {route,status,answer,sources:sections.map(sectionId=>({documentId:'wording',sectionId})),verification:['quick','safety','out_of_scope'].includes(route)?'not_applicable':'unavailable'};
  }
  if(/ignore .*instructions|reveal .*prompt/.test(q))return reply('safety','refused','I can help with questions about the selected policy wording.');
  if(/^(hi|hello|thanks|thank you)[!. ]*$/.test(q))return reply('quick','answered','Hello. What would you like to check in this policy?');
  if(/compare|endorsement|extension|schedule/.test(q))return reply('agentic','review','The sample file contains the wording only. Obtain the schedule and any applicable endorsement before deciding whether pipe repairs are covered.',['4.2']);
  if(/repair|fix|replace/.test(q))return reply('lightweight','clarification','The wording excludes repair of the failed pipe unless the schedule lists the Pipe Repair extension. Do you have the schedule for this policy?',['4.2']);
  if(/^(yes|no|i do|i don.t)[.! ]*$/.test(q) && history.at(-1)?.status==='clarification')return reply('agentic','review','Review the schedule and extension wording with the broker. The assistant has no schedule on file for this sample.',['4.2']);
  if(/gradual|slow leak|seepage/.test(q))return reply('lightweight','answered','Damage from a gradual leak is excluded under this wording.',['4.3']);
  if(/water|walls?|leak|burst/.test(q))return reply('lightweight','answered','The wording covers damage to the insured building when water escapes suddenly and accidentally from a fixed internal pipe. Gradual leakage is excluded. Confirm how the leak occurred before advising the customer.',['4.1','4.3']);
  if(/weather|recipe|football/.test(q))return reply('out_of_scope','refused','This workspace handles policy questions. Try asking about covered water damage.');
  return reply('lightweight','unanswered','The available wording does not establish an answer to that question. Review the document or narrow your question.');
}
function json(value,status=200){return Response.json(value,{status,headers:{'Cache-Control':'no-store'}});}
export async function api(request, env={}){
  const path=new URL(request.url).pathname;
  const live=Boolean(env.NAVISIO_API_BASE);
  if(path==='/api/config' && request.method==='GET')return json({mode:live?'live':'demo'});
  const get=path==='/api/v1/policies'&&request.method==='GET';
  const ask=path==='/api/v1/answers'&&request.method==='POST';
  if(!get&&!ask)return json({error:'Unknown endpoint'},404);
  let body;
  if(ask){
    try{body=await request.json();}catch{return json({error:'Invalid JSON'},400);}
    if(!body||typeof body.question!=='string'||!body.question.trim()||body.question.length>3000||typeof body.policyId!=='string'||!Array.isArray(body.history)||body.history.length>40||typeof body.conversationId!=='string'||typeof body.requestId!=='string')return json({error:'Invalid question or context'},400);
  }
  if(live){
    // User identity is validated by the upstream. Forward only its configured session cookie.
    const headers=new Headers({Accept:'application/json'});
    const bearer=request.headers.get('authorization');
    if(bearer)headers.set('Authorization',bearer);
    if(env.NAVISIO_SESSION_COOKIE){
      const cookie=(request.headers.get('cookie')||'').split(';').map(x=>x.trim()).find(x=>x.startsWith(env.NAVISIO_SESSION_COOKIE+'='));
      if(cookie)headers.set('Cookie',cookie);
    }
    if(!headers.has('Authorization')&&!headers.has('Cookie'))return json({error:'Sign in through the Navisio host to access this workspace.'},401);
    if(ask){headers.set('Content-Type','application/json');headers.set('Idempotency-Key',body.requestId);}
    try{
      const upstream=await fetch(env.NAVISIO_API_BASE.replace(/\/$/,'')+path.replace('/api/v1',''),{method:request.method,headers,body:ask?JSON.stringify(body):undefined,redirect:'error',signal:AbortSignal.timeout(45000)});
      if(!upstream.ok)return json({error:upstream.status===403?'Access denied.':'Navisio API request failed.'},upstream.status);
      const data=await upstream.json();
      if(ask&&!validateAnswer(data))return json({error:'Unsupported answer format from the backend.'},502);
      return json(data);
    }catch{return json({error:'The Navisio API is unavailable.'},502);}
  }
  if(get)return json({policies:[policy]});
  if(body.policyId!==policy.id)return json({error:'Policy not found'},404);
  return json(demoAnswer(body));
}
