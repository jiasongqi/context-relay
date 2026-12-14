"""Local project knowledge, explicit sharing and outcome-based routing."""
import re
import sqlite3
import time
import unicodedata
from contextlib import closing

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field

from sources import clean


def normal(s):
    return " ".join(unicodedata.normalize("NFKC",s).casefold().split())


def words(s):
    terms=set(re.findall(r"[a-z0-9][a-z0-9_.-]+",normal(s)))
    for run in re.findall(r"[\u3400-\u9fff]+",s):
        terms.update(run[i:i+2] for i in range(len(run)-1))
    return terms


class Entry(BaseModel):
    topic: str = Field(min_length=1,max_length=100)
    body: str = Field(min_length=1,max_length=1200)
    shared: bool=False
    days: int=Field(default=90,ge=1,le=3650)
    source: str=Field(default="manual",max_length=80)


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS knowledge(
        id INTEGER PRIMARY KEY, scope TEXT, origin TEXT, topic TEXT, body TEXT,
        fingerprint TEXT, source TEXT, state TEXT, expires INTEGER, created INTEGER)""")
    db.execute("CREATE INDEX IF NOT EXISTS knowledge_lookup ON knowledge(scope,topic,state)")
    db.execute("""CREATE TABLE IF NOT EXISTS outcomes(
        scope TEXT, delivery TEXT, started TEXT, agent TEXT, topic TEXT, seconds INTEGER,
        tokens INTEGER, passed INTEGER, PRIMARY KEY(scope,delivery,started))""")


def save(ledger,entry):
    scope="*" if entry.shared else ledger.scope
    topic=normal(entry.topic)
    body=clean(entry.body).strip()
    if not topic or not body or "[redacted]" in clean(entry.topic+entry.body):
        raise ValueError("请先移除敏感内容或空白字段")
    now=int(time.time())
    with closing(ledger.connect()) as db:
        init(db)
        db.execute("BEGIN IMMEDIATE")
        rows=db.execute("SELECT id,fingerprint FROM knowledge WHERE scope=? AND topic=? AND state!='retired' AND expires>?",
                        (scope,topic,now)).fetchall()
        for ident,fingerprint in rows:
            if fingerprint==normal(body):
                return {"id":ident,"state":"duplicate"}
        state="conflict" if rows else "active"
        if rows:
            db.execute("UPDATE knowledge SET state='conflict' WHERE scope=? AND topic=? AND state='active' AND expires>?",(scope,topic,now))
        ident=db.execute("INSERT INTO knowledge VALUES(NULL,?,?,?,?,?,?,?,?,?)",
            (scope,ledger.scope,topic,body,normal(body),entry.source,state,now+entry.days*86400,now)).lastrowid
        db.commit()
        return {"id":ident,"state":state}


def resolve(ledger,ident,choose):
    with closing(ledger.connect()) as db:
        init(db)
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("SELECT scope,topic,state,expires FROM knowledge WHERE id=? AND scope IN (?, '*')",(ident,ledger.scope)).fetchone()
        if not row or row[2]=="retired":
            raise ValueError("记录已变化")
        if choose:
            if row[2]!="conflict" or row[3]<=time.time():
                raise ValueError("请刷新后选择有效版本")
            db.execute("UPDATE knowledge SET state='retired' WHERE scope=? AND topic=? AND state='conflict'",row[:2])
        db.execute("UPDATE knowledge SET state=? WHERE id=?",("active" if choose else "retired",ident))
        db.commit()


def search(ledger,query="",auto=False):
    with closing(ledger.connect()) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='knowledge'").fetchone():
            return []
        db.row_factory=sqlite3.Row
        rows=db.execute("""SELECT id,scope,topic,body,source,state,expires,created FROM knowledge
            WHERE scope IN (?, '*') ORDER BY id DESC""",(ledger.scope,)).fetchall()
    terms=words(query)
    found=[]
    private={r["topic"] for r in rows if r["scope"]!="*" and r["state"]!="retired" and r["expires"]>time.time()}
    for row in rows:
        d=dict(row)
        d["shared"]=d.pop("scope")=="*"
        if d["state"]!="retired" and d["expires"]<=time.time():
            d["state"]="expired"
        if auto and (d["state"]!="active" or (d["shared"] and d["topic"] in private)):
            continue
        title=d["topic"]
        score=4*len(words(title)&terms)+len(words(d["body"])&terms)
        if query and normal(query) in normal(title+" "+d["body"]):
            score+=10
        if (auto and score<3) or (query and not score):
            continue
        found.append((score,d))
    return [d for _,d in sorted(found,key=lambda x:-x[0])[:3 if auto else 200]]


def record(db,ledger,item):
    init(db)
    from datetime import datetime
    seconds=max(0,int((datetime.fromisoformat(item["finished"])-datetime.fromisoformat(item["started"])).total_seconds()))
    usage=item.get("usage",{})
    tokens=usage.get("total_tokens") or (usage.get("input_tokens",0)+usage.get("output_tokens",0) or None)
    db.execute("INSERT OR IGNORE INTO outcomes VALUES(?,?,?,?,?,?,?,NULL)",
               (ledger.scope,item["id"],item["started"],item["target"],item["goal"],seconds,tokens))


def ranking(ledger,agents,query=""):
    with closing(ledger.connect()) as db:
        init(db)
        rows=db.execute("SELECT agent,topic,seconds,tokens,passed FROM outcomes WHERE scope=?",(ledger.scope,)).fetchall()
    results=[]
    for agent in agents:
        runs=[r for r in rows if r[0]==agent]
        rated=[r for r in runs if r[4] is not None]
        similar=[r for r in rated if len(words(query)&words(r[1]))>=2]
        sample=similar or rated
        positive=sum(r[4] for r in sample)
        seconds=sum(r[2] for r in sample)/max(len(sample),1)
        score=(positive+1)/(len(sample)+2)/(1+seconds/3600)
        results.append(dict(agent=agent,runs=len(runs),rated=len(sample),positive=positive,
                            similar=bool(similar),seconds=round(seconds),score=round(score,4),
                            tokens=sum(r[3] or 0 for r in runs),reported=sum(r[3] is not None for r in runs)))
    return sorted(results,key=lambda r:-r["score"])


def routes(app,ledger,verify,agents):
    @app.get("/knowledge")
    def entries(q:str=""):
        return search(ledger,q[:300])

    @app.post("/knowledge")
    def add(request:Request,entry:Entry):
        verify(request)
        try:
            return save(ledger,entry)
        except ValueError as exc:
            raise HTTPException(422,str(exc))

    @app.post("/knowledge/{ident}")
    def change(request:Request,ident:int,choose:bool=False):
        verify(request)
        try:
            resolve(ledger,ident,choose)
        except ValueError as exc:
            raise HTTPException(409,str(exc))
        return {"ok":True}

    @app.get("/ratings")
    def stats(q:str=""):
        return ranking(ledger,agents,q)

    @app.post("/ratings")
    def rate(request:Request,ident:str,started:str,passed:bool):
        verify(request)
        with closing(ledger.connect()) as db:
            init(db)
            n=db.execute("UPDATE outcomes SET passed=? WHERE scope=? AND delivery=? AND started=?",
                         (int(passed),ledger.scope,ident,started)).rowcount
        if not n:
            raise HTTPException(404,"本轮没有可评价的执行记录")
        return {"ok":True}
