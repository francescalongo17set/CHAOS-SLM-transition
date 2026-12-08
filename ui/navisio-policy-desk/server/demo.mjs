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
    Array.isArray(a.sources) && a.sources.every(s=>typeof s.documentId==='string' && (typeof s.sectionId==='string'||typeof s.chunkId==='string') &&
      (s.title===undefined||typeof s.title==='string') && (s.section===undefined||typeof s.section==='string') && (s.page===undefined||Number.isInteger(s.page)));
}
function fixtureAnswer({question,history}){
  const q=question.trim().toLowerCase();
  function reply(route,status,answer,sections=[]){
    return {route,status,answer,sources:sections.map(sectionId=>({documentId:'wording',sectionId})),verification:['quick','safety','out_of_scope'].includes(route)?'not_applicable':'unavailable'};
  }
  if(/ignore .*instructions|reveal .*prompt/.test(q))return reply('safety','refused','I can help with questions about the available policy wording.');
  if(/^(hi|hello|thanks|thank you)[!. ]*$/.test(q))return reply('quick','answered','Hello. What would you like to check in the documents?');
  if(/compare|endorsement|extension|schedule/.test(q))return reply('agentic','review','The sample file contains the wording only. Obtain the schedule and any applicable endorsement before deciding whether pipe repairs are covered.',['4.2']);
  if(/repair|fix|replace/.test(q))return reply('lightweight','clarification','The wording excludes repair of the failed pipe unless the schedule lists the Pipe Repair extension. Do you have the schedule for this policy?',['4.2']);
  if(/^(yes|no|i do|i don.t)[.! ]*$/.test(q) && history.at(-1)?.status==='clarification')return reply('agentic','review','Review the schedule and extension wording with the broker. The assistant has no schedule on file for this sample.',['4.2']);
  if(/gradual|slow leak|seepage/.test(q))return reply('lightweight','answered','Damage from a gradual leak is excluded under this wording.',['4.3']);
  if(/water|walls?|leak|burst/.test(q))return reply('lightweight','answered','The wording covers damage to the insured building when water escapes suddenly and accidentally from a fixed internal pipe. Gradual leakage is excluded. Confirm how the leak occurred before advising the customer.',['4.1','4.3']);
  if(/weather|recipe|football/.test(q))return reply('out_of_scope','refused','This workspace handles policy questions. Try asking about covered water damage.');
  return reply('lightweight','unanswered','The available wording does not establish an answer to that question. Review the document or narrow your question.');
}
const stop=new Set('a an the we i my what which does do is are this to from in for it how and of about me can with policy cover covered insurance document tell would damage'.split(' '));
function tokens(text){return [...new Set(text.toLowerCase().match(/[\p{L}\p{N}]+/gu)||[])].filter(t=>t.length>2&&!stop.has(t));}
const travel={id:'travel',title:'Travel protection wording',chunks:[{id:'travel-2.1',heading:'Delayed baggage',page:3,excerpt:'When checked baggage is delayed more than 12 hours, essential replacement items are covered up to €150 in this example policy.'}]};
export function demoAnswer(payload,privateDocuments=[]){
  const events=[];
  const event=(stage,detail,state='Demo')=>events.push({stage,detail,state});
  const {question,history}=payload;
  event('Question received','Conversation context attached.');
  events[0].attachmentCount=new Set(payload.attachmentIds||[]).size;
  const fixture=fixtureAnswer(payload);
  event('Safety check','Applied the example safety rule.');
  let answer={...fixture};
  let selected=[];
  if(fixture.route!=='safety'){
    event('Decision model','Scope and complexity simulated with example rules.');
    if(['lightweight','agentic'].includes(fixture.route)){
      let terms=tokens(question);
      if(!terms.length||/^(what about (it|that)|and how much|how much|what about the limit)/i.test(question)){
        terms=[...new Set([...terms,...tokens(history.filter(m=>m.role==='user').at(-1)?.text||'')])];
      }
      const docs=[...privateDocuments,travel];
      const candidates=docs.flatMap(doc=>doc.chunks.map(c=>{
        const words=new Set(tokens(c.heading+' '+c.excerpt));
        const score=terms.filter(t=>words.has(t)).length;
        return {score,source:{documentId:doc.id,documentTitle:doc.title,chunkId:c.id,heading:c.heading,page:c.page,excerpt:c.excerpt}};
      })).filter(c=>c.score>0).sort((a,b)=>b.score-a.score);
      // A demo match needs a distinctive exact term; avoid returning an entire document.
      selected=candidates.filter(c=>c.score===candidates[0]?.score).slice(0,2).map(c=>c.source);
      if(selected.length&&fixture.route==='lightweight'){
        answer={route:'lightweight',status:'answered',verification:'unavailable',answer:'The retrieved wording states:\n'+selected.map(s=>s.excerpt).join('\n\n'),sources:selected};
      }else{
        answer.sources=fixture.sources.map(s=>{const section=policy.documents[0].sections.find(c=>c.id===s.sectionId);return {...s,chunkId:'HP-2048-'+s.sectionId,documentTitle:'Home protection wording',heading:section.title,page:8,excerpt:section.text};});
      }
    }
    event('Dispatcher',answer.route.replaceAll('_',' '));
    if(['lightweight','agentic'].includes(answer.route)){
      event('Retrieval',answer.sources.length+' matching passages returned by the demo retriever.');
      event(answer.route==='agentic'?'Agentic processing':'Response generation',answer.route==='agentic'?'Agentic executor is unavailable.':'Composed a response from example wording.',answer.route==='agentic'?'Stub':'Demo');
      event('Verification','Verifier is unavailable.','Stub');
    }else event('Response generation','Prepared the example route response.');
  }
  if(fixture.route==='safety')event('Response generation','Prepared the safety response.');
  event('Answer returned',answer.status);
  return {...answer,trace:events};
}
