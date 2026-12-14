import Center from "./Center"
import Workspace from "./Workspace"
import Bridge from "./Bridge"
import {useEffect,useState} from "react"
import {createRoot} from "react-dom/client"

type Item = {task:string,goal:string,agent:string,version:number,branch:string,commit:string|null,
  progress:string,next_step:string,evidence:string,files:string[],changed:string[],recorded:string,
  state:"unknown"|"changed"|"unchanged"}
const label={unknown:"未关联文件",changed:"文件已变动 · 需复验",unchanged:"关联文件未变"}
function Details({item:n}:{item:Item}){
  return <>
    <div className="row"><small>{n.agent} · v{n.version}</small><time>{new Date(n.recorded).toLocaleString()}</time></div>
    <h2>{n.goal}</h2><code>{n.branch} / {n.commit?.slice(0,9) || "未提交"}</code>
    <h3>已完成</h3><p>{n.progress}</p><h3>下一步</h3><p>{n.next_step}</p>
    <h3>验证记录</h3><p>{n.evidence || "未提供证据"}</p>
    <p className={n.state==="changed"?"warn":""}>{label[n.state]}</p>
    {n.files.map(f=><div key={f}><code>{n.changed.includes(f)?"Δ ":"· "}{f}</code></div>)}
  </>
}
type Session={title:string,steps:number,updated:string,status:string}
type Activity={project?:string,state:string,sessions:Session[]}
function GoogleActivity({revision}:{revision:number}){
 const [data,set]=useState<Activity>({state:"loading",sessions:[]})
 const [copied,copy]=useState("")
 useEffect(()=>{
   const controller=new AbortController()
   fetch("/activity",{signal:controller.signal,cache:"no-store"}).then(r=>{
     if(!r.ok)throw Error()
     return r.json()
   }).then(set).catch(()=>{if(!controller.signal.aborted)set({state:"unavailable",sessions:[]})})
   return ()=>controller.abort()
 },[revision])
 const messages:Record<string,string>={missing:"找不到本机会话索引",disabled:"未启用 · 启动看板时添加 --antigravity 项目路径",unavailable:"暂时无法读取会话索引",ready:"暂无匹配会话",loading:"读取中…"}
 const render=(s:Session,i:number)=>{
   const title=s.title || "未命名会话"
   const when=new Date(s.updated).toLocaleString()
   const running=s.status==="RUNNING"
   const state=running?"运行中":s.status==="IDLE"?"空闲":s.status
   return <div className="session" key={i}>
     <small className={running?"running":""}>{state}</small>
     <strong>{title}</strong><time>{s.steps} 步 · {when}</time>
     <button onClick={async()=>{
       try{await navigator.clipboard.writeText(["Google Antigravity",data.project,title,state,when,s.steps+" 步","仅为会话索引，请重新核对实际进度。"].join(" · "));copy(s.updated)}
       catch{copy("error")}
     }}>{copied===s.updated?"已复制":"复制活动摘要"}</button>
   </div>
 }
 return <section className="activity">
  <div className="row"><b>Google Antigravity</b><code>{data.project}</code><time className="push">本机会话索引 · 15 秒刷新</time></div>
  {data.sessions.length?render(data.sessions[0],0):<p>{messages[data.state]}</p>}
  {data.sessions.length>1&&<details><summary>更多近期会话 · {data.sessions.length-1}</summary>{data.sessions.slice(1).map(render)}</details>}
  {copied==="error"&&<p>无法访问剪贴板</p>}
 </section>
}
function App(){
 const [items,set]=useState<Item[]>([]),[project,name]=useState(""),[query,search]=useState("")
 const [task,select]=useState(""),[history,show]=useState<Item[]>([]),[error,fail]=useState("")
 const [revision,refresh]=useState(0),[msg,notify]=useState("")
 const [snapshot,snap]=useState<{agent:string,recorded:string,tracked_count:number,branch:string,paths:string[]}|null>(null)
 const [review,filter]=useState(false)
 const count=items.filter(i=>i.state==="changed").length
 const visible=items.filter(i=>!review||i.state==="changed").filter(n=>(n.task+" "+n.goal+" "+n.agent).toLowerCase().includes(query.toLowerCase()))
 const n=visible.find(x=>x.task===task) || visible[0]
 useEffect(()=>{
   let live=true
   async function load(){
     const r=await fetch("/api",{cache:"no-store"})
     if(!r.ok) throw Error()
     const data=await r.json()
     if(live){snap(data.snapshot);set(data.items);name(data.project);fail("")}
   }
   load().catch(()=>live&&fail("读取失败，请刷新重试"))
   const id=setTimeout(()=>refresh(x=>x+1),15000)
   return ()=>{live=false;clearTimeout(id)}
 },[revision])
 useEffect(()=>{
   let live=true
   notify("")
   if(n) fetch("/api?task="+encodeURIComponent(n.task)).then(r=>r.json())
     .then(d=>{if(live)show(d.items.slice(1))}).catch(()=>live&&fail("历史读取失败"))
   return ()=>{live=false}
 },[n?.task,n?.version,revision])
 return <>
 <header><b>⇄</b><strong>ContextRelay</strong><span>Switch Agents. Keep Your Context.</span>
 <a className="push" style={{color:"#b7adff"}} href="/workspace">会话工作台 ↗</a><a style={{color:"#b7adff"}} href="/center">任务与记忆</a><code>{project}</code><button onClick={()=>refresh(x=>x+1)}>刷新</button></header>
 <Bridge revision={revision}/><GoogleActivity revision={revision}/>
 <main><aside><div className="row">{project} · 任务 <small>{visible.length}</small></div>
 <button aria-pressed={review} onClick={()=>filter(!review)}>{review?"显示全部任务":"仅看需复验"} · {review?items.length:count}</button>
 <input placeholder="搜索任务或 Agent" aria-label="搜索任务或 Agent" value={query} onChange={e=>search(e.target.value)}/>
 {visible.map(i=><button key={i.task} aria-current={i===n} onClick={()=>select(i.task)}>
 <small>{i.task} · v{i.version}</small><div>{i.goal}</div><time>{i.agent}</time> {i.changed.length>0&&<span className="warn">需复验</span>}</button>)}
 <h3>最近一次工作区快照</h3>
 {snapshot?<><small>{snapshot.agent}</small><p>{new Date(snapshot.recorded).toLocaleString()}</p>
 <code style={{overflowWrap:"anywhere"}}>{snapshot.branch}</code>
 <p>已跟踪文件变更 · {snapshot.tracked_count}</p>
 {snapshot.paths.map((path,i)=><p key={i}><code>{path}</code></p>)}</>:<p>等待首次 Stop 事件</p>}
 </aside>
 <article>{error&&<p role="alert">{error}</p>}{n?<>
 <div className="row"><code>{n.task}</code><button className="push" onClick={async()=>{
 try{await navigator.clipboard.writeText(JSON.stringify(n,null,2));notify("已复制")}catch{notify("请手动选择文本")}}}>{msg||"复制交接记录"}</button></div>
 <Details item={n}/><h3>历史版本 · {history.length}</h3>
 {history.filter(i=>i.task===n.task).map(i=><details key={i.version}><summary>v{i.version} · {i.agent}</summary><Details item={i}/></details>)}
 </>:<><h2>{items.length?"没有匹配的任务":"等待首次交接"}</h2><p>在已连接的 Agent 中调用 save_handoff 记录目标、进度和下一步。</p></>}</article></main>
 <footer>随时切换 Agent，工作无需重新开始。<span>LOCAL / 15s</span></footer></>
}
createRoot(document.getElementById("root")!).render(location.pathname==="/center"?<Center/>:location.pathname==="/workspace"?<Workspace/>:<App/>)
