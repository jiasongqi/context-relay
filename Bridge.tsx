import {useEffect,useState} from "react"
const agents=["Antigravity","Codex","Claude Code"]
const label=(a:string)=>a==="Antigravity"?"Google Antigravity":a
type Row={sid:string,title:string,updated:string}
type Draft={sid:string,updated:string,source:string,goal:string,progress:string,next_step:string}
type Delivery=Draft & {target:string,id:string,state:string,error?:string,pid?:number,exit_code?:number}
export default function Bridge({revision}:{revision:number}){
 const [source,choose]=useState(agents[0]),[target,to]=useState(agents[1])
 const [items,list]=useState<Row[]>([]),[draft,edit]=useState<Draft|null>(null)
 const [queue,update]=useState<Record<string,Delivery|null>>({})
 const [project,name]=useState(""),[token,auth]=useState(""),[error,warn]=useState("")
 const [busy,lock]=useState(false),[epoch,refresh]=useState(0)

 const [review,check]=useState(false)
 const [tip,advise]=useState("")
 useEffect(()=>{
   let live=true
   advise("")
   if(!draft)return
   const timer=setTimeout(()=>fetch("/ratings?q="+encodeURIComponent(draft.goal.slice(0,250)))
    .then(r=>r.json()).then(rows=>{
      if(!live)return
      const best=rows.find((r:{agent:string,rated:number,score:number})=>r.agent!==source&&r.rated>0&&r.score>0.5)
      if(best)advise(best.agent)
    }).catch(()=>{}),350)
   return ()=>{live=false;clearTimeout(timer)}
 },[draft?.goal,source])
 const url="/bridge?source="+encodeURIComponent(source)
 useEffect(()=>{
   let live=true
   fetch(url).then(async r=>{
     if(!live||r.status===404)return
     if(!r.ok)throw Error()
     const x=await r.json()
     if(live){name(x.project);list(x.data);auth(x.token);update(x.deliveries)}
   }).catch(()=>live&&warn("会话读取失败"))
   return ()=>{live=false}
 },[source,revision,epoch])
 async function request(path:string,body?:object){
   lock(true);warn("")
   try{
     const r=await fetch(path,body?{method:"POST",headers:{"Content-Type":"application/json","X-Relay":token},body:JSON.stringify(body)}:{})
     const x=await r.json()
     if(!r.ok)throw Error(typeof x.detail==="string"?x.detail:"请检查交接内容")
     if(body){if(x.state!=="cancelled"){location.href="/workspace?agent="+encodeURIComponent(x.target);return}update(q=>({...q,[x.target]:x}));edit(null);refresh(v=>v+1)}else{check(false);edit({...x.data,next_step:x.data.next_step||"先核对当前分支、已有改动和验证记录，再继续尚未完成的工作。"});auth(x.token)}
   }catch(e){warn(String(e))}finally{lock(false)}
 }
 if(!project&&!error)return null
 return <section className="activity bridge">
   <div className="row"><b>跨 Agent 接手</b><code>{project}</code><time className="push">本机交接 · 在工作台内执行</time></div>
   <div className="row">{agents.map(a=><button disabled={busy} key={a} aria-current={source===a} onClick={()=>{if(a===source)return;choose(a);edit(null);list([]);warn("");to(agents.find(v=>v!==a)!)}}>{label(a)}</button>)}</div>
   {error&&<p role="alert">{error}</p>}
   {!draft?(items.length?items.map(i=><div key={i.sid} className="session">
     <strong>{i.title}</strong><time>{new Date(i.updated).toLocaleString()}</time>
     <button disabled={busy} onClick={()=>request(url+"&sid="+i.sid)}>预览交接</button></div>):<p>暂无匹配会话</p>):<>
     <p>请核对摘录并移除敏感内容。确认后将进入会话页，目标客户端会将摘录发送给所配置的模型。</p>
     {(["goal","progress","next_step"] as const).map((field,i)=><label key={field}>{["任务目标","进度摘录 · 未验证","接下来要做什么"][i]}
       <textarea placeholder={i===1?"未提取到公开回复。请补充进度，或由接手方重新核实。":""} rows={i===1?6:3} maxLength={[500,1800,800][i]} value={draft[field]} onChange={e=>edit({...draft,[field]:e.target.value})}/></label>)}
     <div className="row"><button onClick={()=>edit(null)}>返回</button>交给
       <select aria-label="接手方" value={target} onChange={e=>to(e.target.value)}>{agents.filter(a=>a!==source).map(a=><option key={a} value={a}>{label(a)}</option>)}</select>
       {tip&&tip!==target&&<button onClick={()=>to(tip)}>按历史评价推荐 · {tip}</button>}
       {target!=="Codex"&&<label><input type="checkbox" style={{width:"auto"}} checked={review} onChange={e=>check(e.target.checked)}/>完成后将目标与最后回复摘录发给 Codex 只读复核</label>}
       <button className="send" disabled={busy||!draft.goal.trim()||!draft.next_step.trim()||["pending","started"].includes(queue[target]?.state??"")} onClick={()=>request("/bridge?launch=true",{...draft,target,review:review&&target!=="Codex"})}>交接并启动 {label(target)}</button></div>
   </>}
   {Object.values(queue).map(d=>d&&d.state!=="cancelled"&&<div className="session" key={d.id}>
     <a style={{color:'#b7adff'}} href={'/workspace?agent='+encodeURIComponent(d.target)}>进入会话</a><small>{label(d.source)} → {label(d.target)}</small><strong>{d.goal.slice(0,70)}</strong>
     {["pending","failed","launch_error"].includes(d.state)?<>
       {d.state==="failed"&&<span className="warn">{label(d.target)} 已退出（代码 {d.exit_code}），请检查终端或重试</span>}
       {d.state==="launch_error"&&<span className="warn">{d.error}</span>}
       <button className="send" disabled={busy} onClick={()=>request("/start?target="+encodeURIComponent(d.target)+"&ident="+d.id,{})}>立即用 {label(d.target)} 接手</button>
       <button disabled={busy} onClick={()=>request("/cancel?target="+encodeURIComponent(d.target)+"&ident="+d.id,{})}>取消交接</button>
     </>:<time>{d.state==="started"?"后台运行中 · PID "+d.pid:d.state==="exited"?"本轮已结束":"启动钩子已读取 · 执行待确认"}</time>}</div>)}
 </section>
}
