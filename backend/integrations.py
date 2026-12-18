import asyncio
import time
import httpx
from fastapi import HTTPException
from pydantic import ValidationError
from . import config
from .models import Page
from .db import db

status = {'state': 'Отключён', 'last': None}
lock = asyncio.Lock()

async def poll(client):
    from .service import record
    if not config.SOURCE:
        raise HTTPException(409, "Укажите SOURCE_URL и SOURCE_TOKEN в .env")
    async with lock:
        with db() as c:
            row = c.execute("SELECT v FROM meta WHERE k='cursor'").fetchone()
        try:
            resp = await client.get(config.SOURCE, headers={"Authorization": "Bearer " + config.TOKEN},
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
        resp = await client.post(f"https://api.telegram.org/bot{config.BOT}/sendMessage", json=payload)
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
