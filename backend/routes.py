from typing import Annotated, Literal
import httpx
from fastapi import APIRouter, HTTPException
from pydantic import Field
from . import config, monitor, service
from .auth import admin, permit
from .db import sandbox
from .models import Ack, Event, Rule
from .integrations import poll

router = APIRouter()

@router.post("/events", dependencies=[permit(config.ADMIN, config.INGEST)], summary="Принять событие с уникальным ID")
async def ingest(event: Event):
    return service.record([event])


@router.post("/poll", dependencies=admin, summary="Забрать страницу из API источника")
async def sync():
    if sandbox.get():
        raise HTTPException(409,"Опрос доступен в рабочем режиме")
    async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
        return await poll(client)


@router.post("/demo", dependencies=admin, summary="Создать пять тестовых событий")
async def demo():
    return service.demo()


@router.post("/rules", dependencies=admin, summary="Добавить правило")
async def add(rule: Rule):
    return service.add(rule)


@router.put("/rules/{rid}", dependencies=admin, summary="Изменить правило и начать отсчёт заново")
async def edit(rid: int, rule: Rule):
    return service.edit(rid, rule)


@router.delete("/rules/{rid}", dependencies=admin, summary="Удалить правило")
async def remove(rid: int):
    return service.remove(rid)


@router.post("/checks", dependencies=[permit(config.ADMIN, config.INGEST)], summary="Принять результаты проверок серверов")
async def checks(batch: Annotated[list[monitor.Probe], Field(min_length=1,max_length=500)]):
    return service.checks(batch)


@router.put("/monitor", dependencies=admin, summary="Порог аварии, срок актуальности и получатель")
async def configure(route: monitor.Route):
    return service.configure(route)


@router.post("/summary", dependencies=admin, summary="Поставить сводку в очередь Telegram")
async def summary():
    return service.summary()


@router.post("/incidents/{iid}/ack", dependencies=admin, summary="Взять инцидент в работу")
async def ack(iid: int, data: Ack):
    return service.ack(iid, data)


@router.post("/alerts/{aid}/retry",dependencies=admin,summary="Повторить неудачную отправку")
async def retry(aid:int):
    return service.retry(aid)


@router.post("/scenario/{action}",dependencies=admin,summary="Смоделировать проверку в деморежиме")
async def scenario(action: Literal["fail","recover","refresh","reset"], node:str="de27"):
    return service.scenario(action, node)


@router.get("/dashboard", dependencies=admin, summary="Сводка, история мониторинга и сообщения")
async def dashboard(hours: Literal["1","24","168","0"]="24"):
    return service.dashboard(hours)
