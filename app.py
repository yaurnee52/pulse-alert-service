import asyncio
import json
import os
import monitor
from contextvars import ContextVar
sandbox = ContextVar('sandbox', default=False)
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Literal, Annotated

import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Security
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, ValidationError

ROOT = Path(__file__).parent
load_dotenv(ROOT / ".env")
DB = ROOT / "pulse.db"
ADMIN = os.getenv("ADMIN_KEY") or secrets.token_urlsafe(24)
INGEST = os.getenv("INGEST_KEY") or secrets.token_urlsafe(24)
BOT = os.getenv("BOT_TOKEN", "")
SOURCE = os.getenv("SOURCE_URL", "")
TOKEN = os.getenv("SOURCE_TOKEN", "")
auth = HTTPBearer()
status = {"state": "Отключён", "last": None}
lock = asyncio.Lock()


@contextmanager
def db():
    conn = sqlite3.connect(DB.with_suffix(".demo.db") if sandbox.get() else DB)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


class Event(BaseModel):
    id: str = Field(min_length=1, max_length=128)
    kind: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,64}$")
    message: str = Field(min_length=1, max_length=800)


class Page(BaseModel):
    events: list[Event] = Field(default_factory=list, max_length=500)
    checks: list[monitor.Probe] = Field(default_factory=list, max_length=500)
    cursor: str = Field(max_length=256)


class Rule(BaseModel):
    name: str = Field(min_length=1, max_length=70)
    kind: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,64}$")
    count: int = Field(ge=1, le=10000)
    seconds: int = Field(ge=1, le=86400)
    chat: str = Field(pattern=r"^(demo|-?[1-9][0-9]{0,18})$")
    topic: int | None = Field(default=None, ge=1)
    enabled: bool = True
    level: Literal["info", "warning", "critical"]


def init():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS rules(id INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT, since REAL);
        CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, kind TEXT, message TEXT, ts REAL);
        CREATE INDEX IF NOT EXISTS by_kind ON events(kind,ts);
        CREATE TABLE IF NOT EXISTS alerts(id INTEGER PRIMARY KEY, ts REAL, body TEXT, chat TEXT,
            topic INTEGER, state TEXT, tries INTEGER DEFAULT 0, due REAL DEFAULT 0, error TEXT);
        CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
        """)
        monitor.schema(c)
        if not c.execute("SELECT 1 FROM meta WHERE k='init'").fetchone():
            for name, kind, n, level in [
                ("Новая подписка", "subscription.created", 1, "info"),
                ("Ошибки подключения", "connection.error", 3, "critical"),
                ("Отказ оплаты", "payment.failed", 1, "warning")
            ]:
                rule = Rule(name=name, kind=kind, count=n, seconds=60, chat="demo", level=level)
                c.execute("INSERT INTO rules(data,since) VALUES (?,0)", (rule.model_dump_json(),))
            c.execute("INSERT INTO meta VALUES ('init','1')")


def permit(*keys):
    def check(credentials: HTTPAuthorizationCredentials = Security(auth)):
        if not any(secrets.compare_digest(credentials.credentials.encode(), k.encode()) for k in keys):
            raise HTTPException(403, "Неверный ключ")
    return Depends(check)


admin = [permit(ADMIN)]


def record(events, cursor=None, checks=None):
    added = triggered = 0
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        for e in events:
            now = time.time()
            if not c.execute("INSERT OR IGNORE INTO events VALUES (?,?,?,?)",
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
            c.execute("INSERT OR REPLACE INTO meta VALUES ('cursor',?)", (cursor,))
    return {"accepted": added, "alerts": triggered, **extra}


async def poll(client):
    if not SOURCE:
        raise HTTPException(409, "Укажите SOURCE_URL и SOURCE_TOKEN в .env")
    async with lock:
        with db() as c:
            row = c.execute("SELECT v FROM meta WHERE k='cursor'").fetchone()
        try:
            resp = await client.get(SOURCE, headers={"Authorization": "Bearer " + TOKEN},
                                    params={"cursor": row[0] if row else ""})
            resp.raise_for_status()
            page = Page.model_validate_json(resp.content)
            result = record(page.events, page.cursor, page.checks)
            status.update(state="Подключён", last=time.time())
            return result
        except (httpx.HTTPError, ValidationError) as exc:
            status["state"] = (f"HTTP {exc.response.status_code}" if isinstance(exc, httpx.HTTPStatusError)
                               else "Ошибка формата" if isinstance(exc, ValidationError) else "Ошибка сети")
            raise HTTPException(502, status["state"]) from None


async def deliver(client):
    with db() as c:
        row = c.execute("SELECT * FROM alerts WHERE state='pending' AND due<=? ORDER BY id LIMIT 1",
                        (time.time(),)).fetchone()
    if not row:
        return
    payload = {"chat_id": row["chat"], "text": row["body"], "link_preview_options": {"is_disabled": True}}
    if row["topic"]:
        payload["message_thread_id"] = row["topic"]
    tries = row["tries"] + 1
    delay = 2 ** tries
    state, error = "pending", "Ошибка сети"
    try:
        resp = await client.post(f"https://api.telegram.org/bot{BOT}/sendMessage", json=payload)
        data = resp.json()
        if resp.is_success and data.get("ok"):
            state, error = "sent", None
        else:
            error = f"Telegram HTTP {resp.status_code}"
            if resp.status_code == 429:
                delay = int(data.get("parameters", {}).get("retry_after", 30))
            elif resp.status_code < 500:
                state = "failed"
    except (httpx.HTTPError, ValueError, AttributeError, TypeError):
        pass
    if tries >= 5 and state == "pending":
        state = "failed"
    with db() as c:
        c.execute("UPDATE alerts SET state=?,tries=?,due=?,error=? WHERE id=?",
                  (state, tries, time.time()+delay, error, row["id"]))


async def loop(job, interval):
    async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
        while True:
            try:
                await job(client)
            except HTTPException:
                pass
            except Exception as exc:
                print(job.__name__, type(exc).__name__, flush=True)
            await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(app):
    if SOURCE and (not TOKEN or not SOURCE.startswith(("https://", "http://127.0.0.1:", "http://localhost:"))):
        raise RuntimeError("Нужны SOURCE_TOKEN и HTTPS либо локальный URL")
    init()
    token = sandbox.set(True)
    try:
        init()
        with db() as c:
            if not c.execute("SELECT 1 FROM nodes").fetchone():
                monitor.seed(c)
    finally:
        sandbox.reset(token)
    if not os.getenv("ADMIN_KEY"):
        print("Local admin key:", ADMIN, flush=True)
    jobs = []
    if SOURCE:
        jobs.append(asyncio.create_task(loop(poll, 15)))
    if BOT:
        jobs.append(asyncio.create_task(loop(deliver, 1.1)))
    yield
    for task in jobs:
        task.cancel()
    await asyncio.gather(*jobs, return_exceptions=True)


app = FastAPI(title="Pulse · Alerts API", version="2.0", lifespan=lifespan,
              description="Bearer ADMIN_KEY для управления. Для POST /events также подходит INGEST_KEY.")


@app.get("/", include_in_schema=False)
async def home():
    return FileResponse(ROOT / "index.html")


@app.post("/events", dependencies=[permit(ADMIN, INGEST)], summary="Принять событие с уникальным ID")
async def ingest(event: Event):
    return record([event])


@app.post("/poll", dependencies=admin, summary="Забрать страницу из API источника")
async def sync():
    if sandbox.get():
        raise HTTPException(409,"Опрос доступен в рабочем режиме")
    async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
        return await poll(client)


@app.post("/demo", dependencies=admin, summary="Создать пять тестовых событий")
async def demo():
    if BOT and not sandbox.get():
        raise HTTPException(409, "Демо доступно только без BOT_TOKEN")
    samples = [("subscription.created", "Тариф Plus · 30 дней · 299 ₽"),
               ("payment.failed", "Счёт D-104 · банк отклонил платёж")]
    samples += [("connection.error", f"Узел NL-02 · тайм-аут соединения · попытка {i}") for i in range(1,4)]
    return record([Event(id=secrets.token_hex(12), kind=k, message=m) for k,m in samples])


def validate_target(rule):
    if rule.chat != "demo" and (not BOT or sandbox.get()):
        raise HTTPException(409, "Сначала укажите BOT_TOKEN и перезапустите сервис")


@app.post("/rules", dependencies=admin, summary="Добавить правило")
async def add(rule: Rule):
    validate_target(rule)
    with db() as c:
        return {"id": c.execute("INSERT INTO rules(data,since) VALUES (?,(SELECT count(*) FROM events))",
                                (rule.model_dump_json(),)).lastrowid}


@app.put("/rules/{rid}", dependencies=admin, summary="Изменить правило и начать отсчёт заново")
async def edit(rid: int, rule: Rule):
    validate_target(rule)
    with db() as c:
        if not c.execute("UPDATE rules SET data=?,since=(SELECT count(*) FROM events) WHERE id=?",
                         (rule.model_dump_json(), rid)).rowcount:
            raise HTTPException(404)
    return {"id": rid}


@app.delete("/rules/{rid}", dependencies=admin, summary="Удалить правило")
async def remove(rid: int):
    with db() as c:
        if not c.execute("DELETE FROM rules WHERE id=?", (rid,)).rowcount:
            raise HTTPException(404)
    return {"id": rid}


@app.middleware("http")
async def mode(request, call_next):
    token = sandbox.set(request.headers.get("X-Pulse-Mode") == "demo")
    try:
        return await call_next(request)
    finally:
        sandbox.reset(token)


@app.post("/checks", dependencies=[permit(ADMIN, INGEST)], summary="Принять результаты проверок серверов")
async def checks(batch: Annotated[list[monitor.Probe], Field(min_length=1,max_length=500)]):
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        return monitor.process(c,batch)


@app.put("/monitor", dependencies=admin, summary="Порог аварии, срок актуальности и получатель")
async def configure(route: monitor.Route):
    validate_target(route)
    with db() as c:
        c.execute("INSERT OR REPLACE INTO meta VALUES ('route',?)",(route.model_dump_json(),))
    return route


@app.post("/summary", dependencies=admin, summary="Поставить сводку в очередь Telegram")
async def summary():
    with db() as c:
        dest = monitor.route(c)
        validate_target(dest)
        data = monitor.overview(c)
        if not data["nodes"]:
            raise HTTPException(409,"Ещё нет проверок")
        monitor.queue(c,dest,data["summary"],time.time())
        return {"chat":dest.chat}


class Ack(BaseModel):
    note: str = Field(max_length=250, default="")


@app.post("/incidents/{iid}/ack", dependencies=admin, summary="Взять инцидент в работу")
async def ack(iid: int, data: Ack):
    with db() as c:
        if not c.execute("UPDATE incidents SET ack=?,note=? WHERE id=? AND end IS NULL AND ack IS NULL",
                         (time.time(),data.note,iid)).rowcount:
            raise HTTPException(409,"Инцидент закрыт или уже в работе")
    return {"id":iid}


@app.post("/alerts/{aid}/retry",dependencies=admin,summary="Повторить неудачную отправку")
async def retry(aid:int):
    if not BOT or sandbox.get():
        raise HTTPException(409,"Бот не подключён")
    with db() as c:
        if not c.execute("UPDATE alerts SET state='pending',tries=0,error=NULL,due=0 WHERE id=? AND state='failed'",(aid,)).rowcount:
            raise HTTPException(409,"Повтор недоступен")
    return {"id":aid}


@app.post("/scenario/{action}",dependencies=admin,summary="Смоделировать проверку в деморежиме")
async def scenario(action: Literal["fail","recover","refresh","reset"], node:str="de27"):
    if not sandbox.get():
        raise HTTPException(409,"Только в деморежиме")
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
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


@app.get("/dashboard", dependencies=admin, summary="Сводка, история мониторинга и сообщения")
async def dashboard(hours: Literal["1","24","168","0"]="24"):
    since = time.time()-int(hours)*3600 if int(hours) else 0
    with db() as c:
        def rows(sql, *args):
            return [dict(r) for r in c.execute(sql,args)]
        return dict(**monitor.overview(c),sandbox=sandbox.get(),source=status if not sandbox.get() else {"state":"Симулятор","last":None},
                    bot=bool(BOT) and not sandbox.get(), connected=bool(SOURCE),
                    rules=[dict(id=r["id"], **json.loads(r["data"])) for r in rows("SELECT * FROM rules")],
                    events=rows("SELECT * FROM events WHERE ts>=? ORDER BY ts DESC,rowid DESC LIMIT 300",since),
                    alerts=rows("SELECT * FROM alerts WHERE ts>=? ORDER BY ts DESC,id DESC LIMIT 300",since),
                    kinds=rows("SELECT kind,count(*) n FROM events WHERE ts>=? GROUP BY kind ORDER BY n DESC", since),
                    states=rows("SELECT state,count(*) n FROM alerts WHERE ts>=? GROUP BY state", since),
                    stats=rows("SELECT count(*) n,sum(ok) good,round(avg(ms)) ms FROM checks WHERE ts>=?",since)[0],
                    pending=c.execute("SELECT count(*) FROM alerts WHERE state='pending'").fetchone()[0])
