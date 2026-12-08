import {demoAnswer,policy,validateAnswer} from './demo.mjs';
export {validateAnswer} from './demo.mjs';
function json(value,status=200){return Response.json(value,{status,headers:{'Cache-Control':'no-store'}});}
// The backend scopes the private library to this id: a hash of the session cookie or bearer token (never the credential itself).
async function userId(request,env){
  const name=env.NAVISIO_SESSION_COOKIE;
  const cookie=name&&(request.headers.get('cookie')||'').split(';').map(x=>x.trim()).find(x=>x.startsWith(name+'='));
  const credential=cookie||request.headers.get('authorization');
  if(!credential)return '';
  const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(credential));
  return [...new Uint8Array(digest)].slice(0,12).map(b=>b.toString(16).padStart(2,'0')).join('');
}
export async function api(request, env={}){
  const path=new URL(request.url).pathname;
  const live=Boolean(env.NAVISIO_API_BASE);
  if(path==='/api/config' && request.method==='GET')return json({mode:live?'live':'demo'});
  const get=path==='/api/v1/policies'&&request.method==='GET';
  const ask=path==='/api/v1/answers'&&request.method==='POST';
  const remove=/^\/api\/v1\/library\/[\w.-]+$/.test(path)&&request.method==='DELETE';
  const library=(path==='/api/v1/library'&&['GET','POST'].includes(request.method))||remove;
  if(!get&&!ask&&!library)return json({error:'Unknown endpoint'},404);
  let body;
  if(ask){
    try{body=await request.json();}catch{return json({error:'Invalid JSON'},400);}
    if(!body||typeof body.question!=='string'||!body.question.trim()||body.question.length>3000||!Array.isArray(body.history)||body.history.length>40||typeof body.conversationId!=='string'||typeof body.requestId!=='string')return json({error:'Invalid question or context'},400);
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
    const user=await userId(request,env);
    if(user)headers.set('X-User-Id',user);  // set here, never taken from the caller
    if(env.NAVISIO_API_KEY)headers.set('Authorization','Bearer '+env.NAVISIO_API_KEY);  // the backend's key (Modal); the caller's own token stops here
    if(ask){headers.set('Content-Type','application/json');headers.set('Idempotency-Key',body.requestId);}
    let upload;
    if(library&&request.method==='POST'){
      try{upload=await request.formData();}catch{return json({error:'Expected a file upload.'},400);}
      const file=upload.get('file');
      if(!file||!file.size||file.size>10*1024*1024)return json({error:'Choose a PDF up to 10 MB.'},400);
      if(!/\.pdf$/i.test(file.name||''))return json({error:'Only PDF files are accepted.'},415);
    }
    try{
      const upstream=await fetch(env.NAVISIO_API_BASE.replace(/\/$/,'')+path.replace('/api/v1',''),{method:request.method,headers,body:ask?JSON.stringify(body):upload,redirect:'error',signal:AbortSignal.timeout(140000)});  // 140 s: a cold hosted backend takes minutes; Modal cuts web requests at 150 s
      if(!upstream.ok){
        // Library errors are written for the broker (Italian, already safe to show); everything else stays generic.
        const failure=await upstream.json().catch(()=>({}));
        const detail=library&&[404,413,415,422].includes(upstream.status)?failure.error:'';
        const trace=ask&&Array.isArray(failure.trace)?failure.trace:undefined;
        return json({trace,error:detail||(upstream.status===403?'Access denied.':'Navisio API request failed.')},upstream.status);
      }
      const data=await upstream.json();
      if(ask&&!validateAnswer(data))return json({error:'Unsupported answer format from the backend.'},502);
      return json(data);
    }catch{return json({error:'The Navisio API is unavailable.'},502);}
  }
  if(get)return json({policies:[policy]});
  if(library)return json({error:'Demo library is stored in this browser.'},400);
  if(body.policyId&&body.policyId!==policy.id)return json({error:'Policy not found'},404);
  return json(demoAnswer(body));
}
