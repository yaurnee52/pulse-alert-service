import fixture from './fixture.json';
import { date, duration } from './format';

export function createDemoClient() {
let initial = fixture;
let db;
function resetData(){
 db=JSON.parse(JSON.stringify(initial))
 let offset=Math.floor(Date.now()/1000)-db.nodes[0].last
 for(const x of [...db.nodes,...db.events,...db.incidents,...db.alerts,...db.nodes.flatMap(n=>n.history)])for(const k of ['ts','last','start','end'])if(x[k])x[k]+=offset
 db.nodes.forEach(n=>{n.stale=false;n.state=n.incident?'down':n.failures?'warn':'up'})
}
resetData()
function message(body){db.alerts.unshift({id:Math.random(),ts:Date.now()/1000,body,chat:'demo',state:'demo',tries:0})}
async function request(url,method,body){
 let now=Date.now()/1000,path=url.split('?')[0],id=Number(path.split('/')[2])
 if(path==='/dashboard'){
 const hours = new URLSearchParams(url.split('?')[1]).get('hours') || '24';
 let x=JSON.parse(JSON.stringify(db)),since=hours==='0'?0:now-3600*Number(hours)
 for(let k of ['events','alerts'])x[k]=x[k].filter(y=>y.ts>=since)
 x.states=[{state:'demo',n:x.alerts.length}];x.kinds=[...new Set(x.events.map(y=>y.kind))].map(kind=>({kind,n:x.events.filter(y=>y.kind===kind).length}))
 if(hours==='1'){let h=x.nodes.flatMap(n=>n.history).filter(y=>y.ts>=since);x.stats={n:h.length,good:h.filter(y=>y.ok).length}}
 x.summary='📡 Статус серверов · '+date(now)+' МСК\n✅ В порядке: '+x.nodes.filter(n=>n.state==='up').length+' из '+x.nodes.length+'\n'+x.nodes.filter(n=>n.state!=='up').map(n=>n.country+' · '+n.node+' · '+n.error).join('\n')
 return x}
 if(body?.chat&&body.chat!=='demo')throw Error('Для автономной версии доступен только получатель demo')
 if(path==='/summary'){message((await request('/dashboard')).summary);return {chat:'demo'}}
 if(path==='/monitor'){db.route=body;return {}}
 if(path.startsWith('/rules')){if(method==='DELETE')db.rules=db.rules.filter(r=>r.id!==id);else if(id)Object.assign(db.rules.find(r=>r.id===id),body);else db.rules.push({...body,id:Date.now()});return {}}
 if(path.startsWith('/incidents')){Object.assign(db.incidents.find(i=>i.id===id),{ack:now,note:body.note});return {}}
 if(path==='/scenario/reset'){resetData();return {}}
 if(path==='/demo'){let count=0
 for(let kind of ['subscription.created','payment.failed','connection.error','connection.error','connection.error']){
 let text=kind==='connection.error'?'Тайм-аут NL-02':kind==='payment.failed'?'Отказ банка':'Plus · 30 дней · 299 ₽'
 db.events.unshift({id:Math.random(),kind,message:text,ts:now})
 for(let r of db.rules.filter(r=>r.kind===kind&&r.enabled)){r.times=(r.times||[]).filter(t=>t>=now-r.seconds);r.times.push(now);if(r.times.length>=Number(r.count)){message(r.name+'\n'+text);r.times=[];count++}}}
 return {accepted:5,alerts:count}}
 let target=new URLSearchParams(url.split('?')[1]).get('node'),msgs=[],checks=0
 for(let n of db.nodes.filter(n=>!target||n.node===target)){
 let ok=path.endsWith('recover')||path.endsWith('refresh')&&!n.failures
 checks++;n.last=now;n.ms=ok?n.ms||38:null;n.error=ok?'':'Тайм-аут TLS · нет ответа за 5 с'
 n.history.push({ok,ms:n.ms,error:n.error,ts:now});n.history=n.history.slice(-36)
 db.stats.n++;if(ok)db.stats.good++
 let name=n.country+' ('+n.node+') · '+n.service
 if(ok){if(n.incident){let i=db.incidents.find(i=>i.id===n.incident);i.end=now;msgs.push('🟢 Снова работает: '+name+'\nНе работало '+duration(i)+', с '+date(i.start))}
 Object.assign(n,{state:'up',failures:0,start:null,incident:null})}
 else{if(!n.failures)n.start=now;n.failures++;if(!n.incident&&n.failures>=Number(db.route.threshold)){n.incident=Date.now()+checks;db.incidents.unshift({...n,id:n.incident});msgs.push('🔴 Не работает: '+name+'\nС '+date(n.start)+'\n'+n.error)}
 n.state=n.incident?'down':'warn'}}
 if(msgs.length)message(msgs.join('\n\n'))
 return {checks,notifications:msgs.length}
}


return request;
}
