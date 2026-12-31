from typing import Literal, TypedDict
from pydantic import BaseModel, ConfigDict, Field, field_validator

Intent = Literal["GENERAL_CHAT", "TEXT_TO_SQL", "TEXT_TO_DOCUMENTS", "HYBRID_QUERY", "REPORT_GENERATION", "HELP", "CLARIFICATION", "OUT_OF_SCOPE"]
Language = Literal["english", "urdu", "roman_urdu"]

class Understanding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Intent
    language: Language
    resolved_question: str = Field(min_length=1,max_length=6000)
    followup: bool = False
    db_question: str = Field(default="",max_length=6000)
    doc_question: str = Field(default="",max_length=6000)
    report_format: Literal["csv","xlsx","pdf","table"] = "table"
    clarification: str = Field(default="",max_length=1000)
    reply: str = Field(default="",max_length=2000)
    entities: list[str] = Field(default_factory=list,max_length=24)

    @field_validator("db_question", "doc_question", "clarification", "reply", mode="before")
    @classmethod
    def empty_optional_text(cls, value):
        return "" if value is None else value

    @field_validator("report_format", mode="before")
    @classmethod
    def default_format(cls, value):
        return "table" if value in (None, "") else value

    @field_validator("entities", mode="before")
    @classmethod
    def default_entities(cls, value):
        return [] if value is None else value

    @field_validator("followup", mode="before")
    @classmethod
    def default_followup(cls, value):
        return False if value is None else value

class Memory(TypedDict,total=False):
    active: dict
    pending: str
    pending_scope: dict
    recent: list[dict]
    turn_count: int

class Turn(TypedDict,total=False):
    question: str
    user_id: int
    role: str
    business_user_id: int | None
    memory: Memory
    understanding: dict
    db: dict
    doc: dict
    answer: str
    status: str
    report: dict
    comparison: dict | None
    usage: dict
