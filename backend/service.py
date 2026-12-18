import json
import time
import secrets
from typing import Literal
from fastapi import HTTPException
from . import monitor
from .db import db, sandbox
from . import config
from .models import Ack, Event, Rule
from .integrations import status

def record(events, cursor=None, checks=None):
    added = triggered = 0
    with db() as c:
        c.lock_writes()
        for e in events:
            now = time.time()
            if not c.execute("INSERT INTO events(id,kind,message,ts) VALUES (?,?,?,?) ON CONFLICT(id) DO NOTHING",
                             (e.id, e.kind, e.message, now)).rowcount:
                continue
            added += 1
            for row in c.execute("SELECT * FROM rules").fetchall():
                r = Rule.model_validate_json(row["data"])
                if not r.enabled or r.kind != e.kind:
                    continue
                total = c.execute("SELECT count(*) FROM events WHERE kind=? AND ts>=? AND rowid>?",
                                  (e.kind, now-r.seconds, row["since"])).fetchone()[0]
                if total < r.count:
                    continue
                icon = {"info": "🔵", "warning": "🟠", "critical": "🔴"}[r.level]
                detail = f"{total} за {r.seconds} с · " if r.count > 1 else ""
                body = f"{icon} {r.name}\n{detail}{e.kind}\n{e.message}"
                state = "demo" if r.chat == "demo" else "pending"
                c.execute("INSERT INTO alerts(ts,body,chat,topic,state) VALUES (?,?,?,?,?)",
                          (now, body, r.chat, r.topic, state))
                c.execute("UPDATE rules SET since=(SELECT max(rowid) FROM events) WHERE id=?", (row["id"],))
                triggered += 1
        extra = monitor.process(c,checks) if checks else {}
        if cursor is not None:
            c.execute("INSERT INTO meta VALUES ('cursor',?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (cursor,))
    return {"accepted": added, "alerts": triggered, **extra}




def scenario(action: Literal["fail","recover","refresh","reset"], node:str="de27"):
    if not sandbox.get():
        raise HTTPException(409,"Только в деморежиме")
    with db() as c:
        c.lock_writes()
        if action=="reset":
            for table in ("checks","incidents","nodes","events","alerts"):
                c.execute("DELETE FROM "+table)
            c.execute("UPDATE rules SET since=0")
            c.execute("DELETE FROM meta WHERE k='route'")
            monitor.seed(c)
            return {"reset":True}
        nodes = c.execute("SELECT * FROM nodes").fetchall()
        batch=[]
        for n in nodes:
            if action!="refresh" and n["node"]!=node:
                continue
            ok = not n["failures"] if action=="refresh" else action=="recover"
            batch.append(monitor.Probe(id=secrets.token_hex(12),node=n["node"],country=n["country"],
                         code=n["code"],service=n["service"],ok=ok,ms=(n["ms"] or 38) if ok else None,
                         error="" if ok else "Тайм-аут TLS · нет ответа за 5 с"))
        if not batch:
            raise HTTPException(404,"Узел не найден")
        return monitor.process(c,batch)

def dashboard(hours: Literal["1","24","168","0"]="24"):
    since = time.time()-int(hours)*3600 if int(hours) else 0
    with db() as c:
        def rows(sql, *args):
            return [dict(r) for r in c.execute(sql,args)]
        return dict(**monitor.overview(c),sandbox=sandbox.get(),source=status if not sandbox.get() else {"state":"Симулятор","last":None},
                    bot=bool(config.BOT) and not sandbox.get(), connected=bool(config.SOURCE),
                    rules=[dict(id=r["id"], **json.loads(r["data"])) for r in rows("SELECT * FROM rules")],
                    events=rows("SELECT * FROM events WHERE ts>=? ORDER BY ts DESC,rowid DESC LIMIT 300",since),
                    alerts=rows("SELECT * FROM alerts WHERE ts>=? ORDER BY ts DESC,id DESC LIMIT 300",since),
                    kinds=rows("SELECT kind,count(*) n FROM events WHERE ts>=? GROUP BY kind ORDER BY n DESC", since),
                    states=rows("SELECT state,count(*) n FROM alerts WHERE ts>=? GROUP BY state", since),
                    stats=rows("SELECT count(*) n,sum(ok) good,round(avg(ms)) ms FROM checks WHERE ts>=?",since)[0],
                    pending=c.execute("SELECT count(*) FROM alerts WHERE state='pending'").fetchone()[0])



def validate_target(rule):
    if rule.chat != "demo" and (not config.BOT or sandbox.get()):
        raise HTTPException(409, "Сначала укажите BOT_TOKEN и перезапустите сервис")





def demo():
    if config.BOT and not sandbox.get():
        raise HTTPException(409, "Демо доступно только без BOT_TOKEN")
    samples = [("subscription.created", "Тариф Plus · 30 дней · 299 ₽"),
               ("payment.failed", "Счёт D-104 · банк отклонил платёж")]
    samples += [("connection.error", f"Узел NL-02 · тайм-аут соединения · попытка {i}") for i in range(1,4)]
    return record([Event(id=secrets.token_hex(12), kind=k, message=m) for k,m in samples])


def add(rule: Rule):
    validate_target(rule)
    with db() as c:
        return {"id": c.execute("INSERT INTO rules(data,since) VALUES (?,(SELECT coalesce(max(rowid),0) FROM events)) RETURNING id",
                                (rule.model_dump_json(),)).fetchone()[0]}


def edit(rid: int, rule: Rule):
    validate_target(rule)
    with db() as c:
        if not c.execute("UPDATE rules SET data=?,since=(SELECT coalesce(max(rowid),0) FROM events) WHERE id=?",
                         (rule.model_dump_json(), rid)).rowcount:
            raise HTTPException(404)
    return {"id": rid}


def remove(rid: int):
    with db() as c:
        if not c.execute("DELETE FROM rules WHERE id=?", (rid,)).rowcount:
            raise HTTPException(404)
    return {"id": rid}


def checks(batch: list[monitor.Probe]):
    with db() as c:
        c.lock_writes()
        return monitor.process(c,batch)


def configure(route: monitor.Route):
    validate_target(route)
    with db() as c:
        c.execute("INSERT INTO meta VALUES ('route',?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",(route.model_dump_json(),))
    return route


def summary():
    with db() as c:
        dest = monitor.route(c)
        validate_target(dest)
        data = monitor.overview(c)
        if not data["nodes"]:
            raise HTTPException(409,"Ещё нет проверок")
        monitor.queue(c,dest,data["summary"],time.time())
        return {"chat":dest.chat}


def ack(iid: int, data: Ack):
    with db() as c:
        if not c.execute('UPDATE incidents SET ack=?,note=? WHERE id=? AND "end" IS NULL AND ack IS NULL',
                         (time.time(),data.note,iid)).rowcount:
            raise HTTPException(409,"Инцидент закрыт или уже в работе")
    return {"id":iid}


def retry(aid:int):
    if not config.BOT or sandbox.get():
        raise HTTPException(409,"Бот не подключён")
    with db() as c:
        if not c.execute("UPDATE alerts SET state='pending',tries=0,error=NULL,due=0 WHERE id=? AND state='failed'",(aid,)).rowcount:
            raise HTTPException(409,"Повтор недоступен")
    return {"id":aid}
