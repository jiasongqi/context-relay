import {useEffect,useState} from "react"

type Memory={id:number,topic:string,body:string,shared:boolean,state:string,expires:number,source:string}
type Task={id:string,goal:string,candidates:string[],steps:{id:string,target:string,source:string,queued:string,state:string,archived:boolean}[]}
type Metric={agent:string,rated:number,positive:number,runs:number,similar:boolean,seconds:number,tokens:number,reported:number}
const states:Record<string,string>={active:"可召回",conflict:"结论冲突 · 暂停引用",expired:"已过期",retired:"已停用",failed:"运行失败",started:"执行中",exited:"本轮结束",stopped:"已停止",interrupted:"已中断",pending:"待领取",injected:"已领取",launch_error:"启动失败",cancelled:"已取消"}
export default function Center(){
 const [tab,open]=useState(0),[tasks,group]=useState<Task[]>([]),[mem,set]=useState<Memory[]>([]),[stats,rank]=useState<Metric[]>([])
 const [q,search]=useState(""),[topic,title]=useState(""),[body,write]=useState(""),[shared,share]=useState(false)
 const [days,expire]=useState(90),[source,from]=useState("manual"),[notice,tell]=useState(""),[rev,reload]=useState(0)
 const [project,name]=useState(""),[token,auth]=useState(""),[busy,lock]=useState(false)
 useEffect(()=>{
   let live=true
   const id=setTimeout(async()=>{
     try{
       const [room,ts,ms,rs]=await Promise.all(["/room","/tasks","/knowledge?q="+encodeURIComponent(q),"/ratings?q="+encodeURIComponent(q)].map(async u=>{
         const r=await fetch(u,{cache:"no-store"});if(!r.ok)throw Error();return r.json()
       }))
       if(live){name(room.project);auth(room.token);group(ts);set(ms);rank(rs)}
     }catch{if(live)tell("读取失败，请检查项目设置和服务。")}
   },180)
   return ()=>{live=false;clearTimeout(id)}
 },[rev,q])
 async function post(url:string,payload?:object){
   lock(true)
   try{
    const r=await fetch(url,{method:"POST",headers:{"X-Relay":token,"Content-Type":"application/json"},body:JSON.stringify(payload||{})})
    const d=await r.json()
    if(!r.ok)throw Error(typeof d.detail==="string"?d.detail:"请核对输入")
    tell(d.state==="duplicate"?"相同内容已存在":d.state==="conflict"?"同主题出现冲突，请选择有效版本":"已保存")
    if(payload){write("");title("");share(false);from("manual");search("")}
    reload(x=>x+1)
   }catch(e){tell(String(e))}finally{lock(false)}
 }
 const tabs=["任务轨迹","记忆库","策略评估"]
 return <div className="center">
 <style>{`
 .center a{color:#c2b8ff;text-decoration:none}.center section{max-width:1060px;margin:24px auto;padding:0 16px}
 .center article{background:#181a21;border:1px solid #303240;border-radius:12px;margin:14px 0;padding:20px;overflow-wrap:anywhere}
 .center textarea{width:100%;background:#101116;color:inherit;border:1px solid #45465c;border-radius:8px;font:inherit;padding:10px}
 .center h2{font-size:18px}.center input[type=checkbox],.center input[type=number]{width:auto}
 .center .row{margin:6px 0}.center .primary{background:#bdb4ff;color:#15141c}.center button:disabled{opacity:.5}
 .center .chain{border-left:2px solid #6b60a2;padding:4px 16px;margin:12px 0}
 .center summary{color:#bab4de}.center nav{display:flex;gap:8px;flex-wrap:wrap}
 `}</style>
 <header><b>⇄</b><strong>ContextRelay</strong><code>{project}</code><a href="/workspace" className="push">会话工作台</a><a href="/">看板</a></header>
 <section><nav>{tabs.map((t,i)=><button key={i} aria-current={tab===i} onClick={()=>{open(i);tell("");search("")}}>{t}</button>)}<button className="push" onClick={()=>reload(v=>v+1)}>刷新</button></nav>
 <input aria-label="搜索" value={q} onChange={e=>search(e.target.value)} placeholder={["按任务目标搜索","按主题或正文搜索","输入任务说明，查看相似任务的评价"][tab]}/>
 {notice&&<p role="status" className="warn">{notice}</p>}
 {tab===0&&<>{!tasks.length&&<p>暂无交接任务</p>}{tasks.filter(t=>t.goal.toLowerCase().includes(q.toLowerCase())).map(t=><article key={t.id}>
 <small>任务 {t.id.slice(0,8)} · {t.steps.length} 次交接</small><h2>{t.goal.replace(/<\/?USER_REQUEST>/g,"").slice(0,180)}</h2>
 {t.steps.slice().reverse().map(s=><div className="chain row" key={s.id}><strong>{s.source} → {s.target}</strong><time>{new Date(s.queued).toLocaleString()}</time>{states[s.state]||s.state}<a className="push" href={"/workspace?agent="+encodeURIComponent(s.target)+(s.archived?"&archive="+s.id:"")}>{s.archived?"查看历史":"打开会话"}</a></div>)}
 <details><summary>待复核经验 · {t.candidates.length}</summary>{t.candidates.map((c,i)=><div key={i}><p>{c}</p><button onClick={()=>{write(c);title("");share(false);from(t.id);search("");open(1);tell("请填写主题，核对内容后保存")}}>编辑并收录</button></div>)}</details></article>)}</>}
 {tab===1&&<><article><h2>保存经验</h2><p>同一主题下保留一个有效结论。冲突解决前暂停自动引用。</p>
 <input placeholder="主题，如 Git 分支验收" value={topic} maxLength={100} onChange={e=>title(e.target.value)}/>
 <textarea placeholder="仅保留已验证的经验，避免包含凭据和个人信息" rows={4} maxLength={1200} value={body} onChange={e=>write(e.target.value)}/>
 <div className="row"><label>有效天数 <input type="number" value={days} min={1} max={3650} onChange={e=>expire(+e.target.value)}/></label><label><input type="checkbox" checked={shared} onChange={e=>share(e.target.checked)}/> 所有本机项目可用</label>
 <button className="primary push" disabled={!topic.trim()||!body.trim()||busy||!token} onClick={()=>post("/knowledge",{topic,body,days,shared,source})}>确认保存</button></div>
 <small>相关经验会随任务发送给所选模型。{shared?"其他项目也可能使用这条内容。":"仅当前仓库可用。"}</small></article>
 {mem.map(m=><article key={m.id}><div className="row"><strong>{m.topic}</strong><small>{m.shared?"全局":"项目"} · #{m.id}</small><span className={m.state==="conflict"?"warn":"push"}>{states[m.state]}</span></div>
 <p>{m.body}</p><div className="row"><time>来源 {m.source.slice(0,8)} · {new Date(m.expires*1000).toLocaleDateString()} 到期</time>
 {m.state==="conflict"&&<button disabled={busy} onClick={()=>post("/knowledge/"+m.id+"?choose=true")}>采用此版本</button>}
 {m.state!=="retired"&&<button disabled={busy} onClick={()=>post("/knowledge/"+m.id)}>停用</button>}</div></article>)}</>}
 {tab===2&&<><p>优先参考相似任务，样本不足时参考本项目其他评价。建议分数按验收结果与平均耗时计算。未评价的执行不计入通过率。</p>
 {stats.map(m=><article key={m.agent}><h2>{m.agent}</h2><p>{m.runs} 轮执行 · {m.similar?"相似任务":"项目"}评价 {m.rated} 条 · {m.rated?"通过 "+m.positive+" 条 · 均耗 "+m.seconds+" 秒":"暂无评价"}</p>
 <time>项目 Token 用量 · {m.reported?m.tokens.toLocaleString():"未上报"} · 覆盖 {m.reported} 轮</time></article>)}</>}
 </section></div>
}
