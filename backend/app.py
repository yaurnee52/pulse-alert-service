import os
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from . import config, monitor
from .db import db, sandbox, prepare_namespaces
from .schema import init
from .routes import router
from .integrations import poll, deliver, loop

@asynccontextmanager
async def lifespan(app):
    if config.SOURCE and (not config.TOKEN or not config.SOURCE.startswith(("https://", "http://127.0.0.1:", "http://localhost:"))):
        raise RuntimeError("Нужны SOURCE_TOKEN и HTTPS либо локальный URL")
    prepare_namespaces()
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
        print("Local admin key:", config.ADMIN, flush=True)
    jobs = []
    if config.SOURCE:
        jobs.append(asyncio.create_task(loop(poll, 15)))
    if config.BOT:
        jobs.append(asyncio.create_task(loop(deliver, 1.1)))
    try:
        yield
    finally:
        for task in jobs:
            task.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)


app = FastAPI(title="Pulse · Alerts API", version="3.0", lifespan=lifespan,
              description="Bearer ADMIN_KEY для управления. Для POST /events также подходит INGEST_KEY.")


@app.middleware("http")
async def mode(request, call_next):
    token = sandbox.set(request.headers.get("X-Pulse-Mode") == "demo")
    try:
        return await call_next(request)
    finally:
        sandbox.reset(token)


app.include_router(router)
