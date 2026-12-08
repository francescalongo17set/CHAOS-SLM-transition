export function createClient(getAccessToken) {
  async function request(path, options = {}) {
    const headers = new Headers(options.headers);
    const token = await getAccessToken?.();
    if (token) headers.set('Authorization', 'Bearer ' + token);
    const response = await fetch('/api/' + path, {...options, headers, credentials:'same-origin'});
    const data = await response.json();
    if (!response.ok) throw Object.assign(new Error(data.error || 'Unable to reach the policy service.'), {trace:data.trace});
    return data;
  }
  return {
    config:()=>request('config'), library:()=>request('v1/library'), policies:()=>request('v1/policies'),
    remove:id=>request('v1/library/'+encodeURIComponent(id),{method:'DELETE'}),
    upload:file=>{const body=new FormData();body.append('file',file);return request('v1/library',{method:'POST',body});},
    ask:(payload)=>request('v1/answers',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)})
  };
}
