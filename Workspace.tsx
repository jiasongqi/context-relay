import {useEffect,useRef,useState} from "react"

type Turn={kind:string,text:string,at:string}
type Job={started?:string,id:string,source:string,target:string,branch:string,goal:string,progress:string,next_step:string,state:string,error:string,events?:Turn[],model?:string}
type Room={project:string,models:string[],token:string,deliveries:Record<string,Job|null>}
const labels:Record<string,string>={started:"运行中",exited:"本轮结束",failed:"运行失败",launch_error:"启动失败",stopped:"已停止",interrupted:"旧会话待核对",pending:"待启动",injected:"已领取",cancelled:"已取消"}
const names=["Codex","Claude Code","Antigravity"]
export default function Workspace(){
 const [agent,pick]=useState(new URLSearchParams(location.search).get("agent")||"Codex")
 const [data,set]=useState<Room>(),[msg,write]=useState(""),[model,select]=useState("")
 const [err,warning]=useState(""),[busy,lock]=useState(false),[rev,refresh]=useState(0)
 const [now,clock]=useState(Date.now()),[offline,disconnected]=useState(false)
 const history=useRef<HTMLDivElement>(null)
 const job=data?.deliveries[agent],running=job?.state==="started"
 const last=job?.events?.at(-1)
 const elapsed=(t?:string)=>Math.max(0,Math.floor((now-Date.parse(t||""))/1000)||0)
 const quiet=Math.min(elapsed(last?.at),elapsed(job?.started))
 useEffect(()=>{if(!running)return;const id=setInterval(()=>clock(Date.now()),1000);return ()=>clearInterval(id)},[running])
 useEffect(()=>{
   let live=true,t:number
   async function fetchRoom(){
    try{
     const r=await fetch("/room",{cache:"no-store",signal:AbortSignal.timeout(8000)})
     if(!r.ok)throw Error()
     const result=await r.json()
     if(live){set(result);disconnected(false)}
    }catch{if(live)disconnected(true)}
    finally{if(live)t=window.setTimeout(fetchRoom,running?1300:4500)}
   }
   fetchRoom()
   return ()=>{live=false;clearTimeout(t)}
 },[running,rev])
 useEffect(()=>{const el=history.current;if(el)el.scrollTop=el.scrollHeight},[agent,last?.at])
 async function send(){
   if(!data||!job||busy)return
   lock(true);warning("")
   try{
    const r=await fetch((running?"/stop":"/start")+"?target="+encodeURIComponent(agent)+"&ident="+job.id,{
     method:"POST",headers:{"X-Relay":data.token,"Content-Type":"application/json"},
     body:JSON.stringify({message:msg,model:agent==="Codex"?model||job.model||data.models[0]:undefined})})
    if(!r.ok)throw Error((await r.json()).detail||"提交失败")
    if(!running){const result=await r.json();set({...data,deliveries:{...data.deliveries,[agent]:result}});write("")}
    refresh(x=>x+1)
   }catch(e){warning(String(e))}finally{lock(false)}
 }
 return <div className="desk">
 <style>{`
 .desk{height:100dvh;display:flex;flex-direction:column;background:#101116}
 .desk a{color:#bbb4ff;text-decoration:none;font-size:14px}
 .desk header{padding:13px 3%;background:#16171d}
 .shell{flex:1;display:grid;grid-template-columns:244px minmax(0,1fr);min-height:0}
 .shell aside{overflow:auto}.shell aside button{margin:4px 0;padding:14px}
 .desk time{font-size:12px}.desk .badge{color:#a39afa;letter-spacing:1px;font-size:12px}
 .conversation{display:flex;flex-direction:column;min-height:0;min-width:0}
 .conversation>.row{padding:16px 5%;border-bottom:1px solid #31323c}
 .stream{overflow:auto;flex:1;padding:20px max(5%,calc((100% - 860px)/2));overflow-wrap:anywhere}
 .stream p{line-height:1.85;margin:6px 0 18px}.stream h2{font-size:19px}
 .event{margin:18px 0}.event.user{background:#262538;border-radius:12px;padding:14px 20px;margin-left:10%}
 .event.user p{margin-bottom:0}.event.step{color:#999fb5;font-size:13px}
 .compose{margin:12px max(5%,calc((100% - 860px)/2)) 24px;border:1px solid #414456;border-radius:14px;padding:12px;background:#1a1b23}
 .compose textarea{width:100%;background:transparent;color:inherit;border:none;font:inherit;resize:vertical}
 .compose button{background:#beb6ff;color:#191723;font-weight:600}.compose button:disabled{opacity:.5}
 .compose select{background:#20222c;color:#ddd;border:1px solid #454658;padding:7px;border-radius:6px}
 @media(max-width:720px){.shell{grid-template-columns:100%;grid-template-rows:auto minmax(0,1fr)}.shell aside{display:flex;gap:5px;padding:5px}.shell aside h3,.shell aside time{display:none}.shell aside button{font-size:12px;padding:6px}.compose{margin:6px}.desk header{font-size:14px}.desk .row{gap:5px}}
 `}</style>
 <header><b>⇄</b><strong>ContextRelay</strong><span>会话工作台</span><a href="/" className="push">← 返回看板</a></header>
 <div className="shell"><aside><h3>当前项目 · {data?.project}</h3>
 {names.map(a=>{const d=data?.deliveries[a];return <button key={a} disabled={busy} aria-current={agent===a} onClick={()=>{
   pick(a);write("");select("");warning("");window.history.replaceState(null,"","?agent="+encodeURIComponent(a))
 }}><strong>{a}</strong><div><time>{d?labels[d.state]:"暂无交接"}</time></div></button>})}</aside>
 <div className="conversation">
 <div className="row"><strong>{agent}</strong><code>{job?.branch}</code><small className="push">{job&&labels[job.state]}</small></div>
 <div className="stream" ref={history}>
 {offline&&<p className="warn">连接中断，正在重试。以下为上次收到的状态。</p>}
 {err&&<p className="warn">{err}</p>}
 {!job?<><h2>暂无交接</h2><a href="/">在看板选择来源会话 →</a></>:<>
 <div className="badge">{job.source}　→　{job.target}</div>
 <h2>{job.goal.replace(/<\/?USER_REQUEST>/g,"").trim()}</h2>
 <details><summary>交接记录 · 展开查看</summary><p>{job.progress||"无进度摘录"}</p></details>
 <h3>下一步</h3><p>{job.next_step}</p>
 {job.events?.map((e,i)=><div key={i} className={"event "+e.kind}>
 {(e.kind==="step"||e.kind==="finalizing")?<p><time>{new Date(e.at).toLocaleTimeString()}</time>　{e.text}</p>:<><small>{e.kind==="user"?"你":e.kind==="error"?"请求失败":agent}</small>　<time>{new Date(e.at).toLocaleTimeString()}</time><p className={e.kind==="error"?"warn":""}>{e.text}</p></>}
 </div>)}
 {job.error&&job.events?.at(-1)?.kind!=="error"&&<p className="warn">{job.error}</p>}
 {running&&!offline&&<div role="status"><small>本轮已用 {elapsed(job?.started)} 秒 · {quiet} 秒前收到事件</small>
 {quiet>=30&&<p className="warn">{last?.kind==="finalizing"?"客户端尚未退出":"暂未收到新输出，客户端进程仍在运行。可继续等待或停止本轮。"}</p>}</div>}
 </>}
 </div>
 {job&&job.state!=="cancelled"&&<div className="compose">
 <textarea rows={2} placeholder="补充要求，或直接继续当前任务…" disabled={running||busy} value={msg} maxLength={2400} onChange={e=>write(e.target.value)}/>
 <div className="row">{agent==="Codex"&&<select aria-label="模型" disabled={running||busy} value={model||job.model||data?.models[0]} onChange={e=>select(e.target.value)}>{data?.models.map(m=><option key={m}>{m}</option>)}</select>}
 <button className="push" disabled={busy} onClick={send}>{running?"停止本轮":msg.trim()?"发送":"继续任务 →"}</button></div></div>}
 </div></div></div>
}
