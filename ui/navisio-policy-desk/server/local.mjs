import http from 'node:http';
import worker from '../dist/server/index.js';
http.createServer(async(req,res)=>{
  try{
    const chunks=[];for await(const chunk of req)chunks.push(chunk);
    const headers=new Headers(req.headers);
    // Local dev only: there is no Navisio host to sign the user in, so stand in for it with a fixed session cookie.
    const dev=process.env.NAVISIO_DEV_LOGIN&&process.env.NAVISIO_SESSION_COOKIE;
    if(dev&&!headers.has('authorization')&&!(headers.get('cookie')||'').includes(process.env.NAVISIO_SESSION_COOKIE+'='))headers.set('cookie',process.env.NAVISIO_SESSION_COOKIE+'=dev');
    const request=new Request('http://localhost'+req.url,{method:req.method,headers,body:chunks.length?Buffer.concat(chunks):undefined});
    const result=await worker.fetch(request,process.env);
    res.writeHead(result.status,Object.fromEntries(result.headers));res.end(Buffer.from(await result.arrayBuffer()));
  }catch{res.writeHead(500);res.end('Request failed');}
}).listen(Number(process.env.PORT||3000),process.env.HOST||'127.0.0.1');  // HOST=0.0.0.0 when hosted (mlops/serve_ui.py)
