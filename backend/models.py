from typing import Literal
from pydantic import BaseModel, Field
from . import monitor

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


class Ack(BaseModel):
    note: str = Field(max_length=250, default="")
