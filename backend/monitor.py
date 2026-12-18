"""State machine for ordered probe results. No outbound network requests here."""
from datetime import datetime, timedelta, timezone
from typing import Literal
import json
import time
from pydantic import BaseModel, Field

MSK = timezone(timedelta(hours=3))


class Probe(BaseModel):
    id: str = Field(min_length=1, max_length=128)
    node: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,48}$")
    country: str = Field(min_length=1, max_length=48)
    code: str = Field(pattern="^[A-Z]{2}$")
    service: str = Field(default="Сетевой канал", min_length=1, max_length=48)
    ok: bool
    error: str = Field(default="", max_length=350)
    ms: int | None = Field(default=None, ge=0, le=600000)
    timestamp: int | None = Field(default=None, ge=1, le=4102444800)


class Route(BaseModel):
    chat: str = Field(pattern=r"^(demo|-?[1-9][0-9]{0,18})$")
    topic: int | None = Field(default=None, ge=1)
    threshold: int = Field(default=2, ge=1, le=10)
    stale_minutes: int = Field(default=15, ge=1, le=1440)


def schema(c):
    c.schema("""
    CREATE TABLE IF NOT EXISTS nodes(
        node TEXT, service TEXT, country TEXT, code TEXT, last REAL, ms INTEGER,
        failures INTEGER, start REAL, error TEXT, incident INTEGER,
        PRIMARY KEY(node,service));
    CREATE TABLE IF NOT EXISTS checks(
        id TEXT PRIMARY KEY, node TEXT, service TEXT, ts REAL, ok INTEGER, ms INTEGER, error TEXT);
    CREATE INDEX IF NOT EXISTS history ON checks(node, service, ts);
    CREATE TABLE IF NOT EXISTS incidents(
        id INTEGER PRIMARY KEY, node TEXT, service TEXT, start REAL, "end" REAL, error TEXT,
        ack REAL, note TEXT DEFAULT '');
    """)


def route(c):
    row = c.execute("SELECT v FROM meta WHERE k='route'").fetchone()
    return Route.model_validate_json(row[0]) if row else Route(chat="demo")


def stamp(t):
    return datetime.fromtimestamp(t, MSK).strftime("%d.%m %H:%M")


def label(p):
    flag = "".join(chr(127397+ord(letter)) for letter in p.code)
    return f"{flag} {p.country} ({p.node}) · {p.service}"


def queue(c, dest, text, now):
    state = "demo" if dest.chat == "demo" else "pending"
    c.execute("INSERT INTO alerts(ts,body,chat,topic,state) VALUES (?,?,?,?,?)",
              (now, text, dest.chat, dest.topic, state))


def process(c, probes, now=None):
    now = time.time() if now is None else now
    dest = route(c)
    messages = []
    accepted = 0
    for p in sorted(probes, key=lambda x: x.timestamp or now):
        ts = p.timestamp or now
        old = c.execute("SELECT * FROM nodes WHERE node=? AND service=?", (p.node,p.service)).fetchone()
        if ts > now+30 or (old and ts < old["last"]):
            continue
        if not c.execute("INSERT INTO checks(id,node,service,ts,ok,ms,error) VALUES (?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING",
                         (p.id,p.node,p.service,ts,int(p.ok),p.ms,p.error)).rowcount:
            continue
        accepted += 1
        incident = old["incident"] if old else None
        failures = old["failures"] if old else 0
        start = old["start"] if failures else ts
        reason = "" if p.ok else p.error or "Нет ответа"
        if p.ok:
            if incident:
                c.execute('UPDATE incidents SET "end"=? WHERE id=?', (ts,incident))
                messages.append(f"🟢 Снова работает: {label(p)}\nНе работало {int((ts-start)//60)} мин, с {stamp(start)}")
            incident, failures, start = None, 0, None
        else:
            failures += 1
            if not incident and failures >= dest.threshold:
                incident = c.execute("INSERT INTO incidents(node,service,start,error) VALUES (?,?,?,?) RETURNING id",
                                     (p.node,p.service,start,reason)).fetchone()[0]
                messages.append(f"🔴 Не работает: {label(p)}\nС {stamp(start)} (уже {int((ts-start)//60)} мин)\n{reason}")
        c.execute("INSERT INTO nodes VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(node,service) DO UPDATE SET country=excluded.country, code=excluded.code, last=excluded.last, ms=excluded.ms, failures=excluded.failures, start=excluded.start, error=excluded.error, incident=excluded.incident",
                  (p.node,p.service,p.country,p.code,ts,p.ms,failures,start,reason,incident))
    parts = []
    for msg in messages:
        if parts and len(parts[-1])+len(msg)<3700:
            parts[-1] += "\n\n"+msg
        else:
            parts.append(msg)
    for part in parts:
        queue(c,dest,part,now)
    return dict(checks=accepted, skipped=len(probes)-accepted, notifications=len(parts))


def overview(c):
    dest = route(c)
    now = time.time()
    nodes = []
    for row in c.execute("SELECT * FROM nodes ORDER BY incident IS NULL, failures DESC, node"):
        n = dict(row)
        n["stale"] = now-n["last"] > dest.stale_minutes*60
        n["state"] = ("down" if n["incident"] else "stale" if n["stale"] else
                      "warn" if n["failures"] else "up")
        n["history"] = [dict(x) for x in c.execute(
            "SELECT ts,ok,ms,error FROM checks WHERE node=? AND service=? ORDER BY ts DESC,rowid DESC LIMIT 36",
            (n["node"],n["service"]))][::-1]
        nodes.append(n)
    good = sum(n["state"]=="up" for n in nodes)
    lines = [f"📡 Статус серверов · {stamp(now)} МСК",f"✅ В порядке: {good} из {len(nodes)}"]
    icons = {"down":"🔴","warn":"🟡","stale":"⚪"}
    for n in nodes:
        if n["state"]!="up":
            lines.append(f'{icons[n["state"]]} {n["country"]} ({n["node"]}) · {n["service"]} · ' +
                         ("нет свежих данных" if n["stale"] else n["error"][:90]))
    return dict(nodes=nodes, route=dest.model_dump(), summary="\n".join(lines)[:3800],
                incidents=[dict(x) for x in c.execute("""SELECT i.*,n.country,n.code FROM incidents i
                    JOIN nodes n USING(node,service) ORDER BY i."end" IS NULL DESC,i.start DESC LIMIT 300""")])


def seed(c):
    import random
    rng = random.Random(31)
    now = int(time.time())
    regions = [("de27","Германия","DE",42),("fi60","Финляндия","FI",32),
               ("nl58","Нидерланды","NL",39),("ee64","Эстония","EE",24),
               ("gb62","Англия","GB",56),("no65","Норвегия","NO",51),
               ("pl61","Польша","PL",29),("se63","Швеция","SE",41)]
    for i in range(72):
        t = now-(71-i)*120
        batch = []
        for j,(node,country,code,base) in enumerate(regions):
            ok = not ((j==0 and i>=66) or (j==1 and i==71) or
                      (j in (2,3) and 47<=i<59) or (j==5 and 8<=i<12))
            batch.append(Probe(id=f"seed-{i}-{j}", node=node,country=country,code=code,
                               ok=ok,ms=base+rng.randint(-6,8) if ok else None,
                               error="" if ok else "Тайм-аут TLS · нет ответа за 5 с",timestamp=t))
        process(c,batch,t)
    for i in range(39):
        t = now-80-i*635
        kind = "payment.failed" if i%7==3 else "subscription.created"
        msg = f"Счёт D-{140-i} · отказ банка" if kind=="payment.failed" else f"Plus · 30 дней · 299 ₽ · заказ D-{140-i}"
        c.execute("INSERT INTO events(id,kind,message,ts) VALUES (?,?,?,?)",(f"demo-{i}",kind,msg,t))
        queue(c,Route(chat="demo"),("🟠 Отказ оплаты" if kind=="payment.failed" else "🔵 Новая подписка")+"\n"+msg,t)
