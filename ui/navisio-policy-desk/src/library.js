const database=new Promise((resolve,reject)=>{
  const request=indexedDB.open('navisio-demo-library',1);
  request.onupgradeneeded=()=>request.result.createObjectStore('documents',{keyPath:'id'});
  request.onsuccess=()=>resolve(request.result);
  request.onerror=()=>reject(request.error);
});
async function store(action,write=false){
  const db=await database;
  return new Promise((resolve,reject)=>{
    const tx=db.transaction('documents',write?'readwrite':'readonly');
    const req=action(tx.objectStore('documents'));
    tx.oncomplete=()=>resolve(req.result);
    tx.onabort=tx.onerror=()=>reject(tx.error||req.error);
  });
}
export const listLocal=()=>store(s=>s.getAll());
export const deleteLocal=id=>store(s=>s.delete(id),true);
export async function saveLocal(file){
  let pages=[];
  if(/\.pdf$/i.test(file.name)){
    const pdfjs=await import('pdfjs-dist');
    pdfjs.GlobalWorkerOptions.workerSrc='/pdf.worker.mjs';
    const pdf=await pdfjs.getDocument({data:await file.arrayBuffer(),isEvalSupported:false}).promise;
    try{for(let n=1;n<=pdf.numPages;n++){
      const page=await pdf.getPage(n);const content=await page.getTextContent();
      pages.push(content.items.map(item=>(item.str||'')+(item.hasEOL?'\n':' ')).join(''));
    }}finally{await pdf.destroy();}
  }else pages=[await file.text()];
  const id=crypto.randomUUID(),chunks=[];
  pages.forEach((page,p)=>{for(const paragraph of page.split(/\n\s*\n/)){
    const words=paragraph.trim().split(/\s+/).filter(Boolean);
    for(let i=0;i<words.length;i+=75){const excerpt=words.slice(i,i+75).join(' ');
      chunks.push({id:id+'-'+chunks.length,page:/\.pdf$/i.test(file.name)?p+1:null,heading:excerpt.split(/\s+/).slice(0,7).join(' '),excerpt});
    }
  }});
  if(!chunks.length)throw Error('No readable text found. For scanned PDFs, upload a text version.');
  const doc={id,title:file.name,chunks};await store(s=>s.put(doc),true);return doc;
}
