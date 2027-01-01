from typing import Literal, TypedDict
from pydantic import BaseModel, ConfigDict, Field, field_validator

Intent = Literal["GENERAL_CHAT", "TEXT_TO_SQL", "TEXT_TO_DOCUMENTS", "HYBRID_QUERY", "REPORT_GENERATION", "HELP", "CLARIFICATION", "OUT_OF_SCOPE"]
Language = Literal["english", "urdu", "roman_urdu"]

class Constraint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    meaning: str = Field(min_length=1,max_length=400)
    evidence: str = Field(min_length=1,max_length=400)

class ScopeRemoval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    evidence: str = Field(min_length=1,max_length=400)

class SemanticScope(BaseModel):
    """Model-proposed delta, never an executable SQL representation."""
    model_config = ConfigDict(extra="forbid")
    population: str = Field(default="",max_length=300)
    population_evidence: str = Field(default="",max_length=400)
    constraints: list[Constraint] = Field(default_factory=list,max_length=16)
    remove: list[ScopeRemoval] = Field(default_factory=list,max_length=16)

    @field_validator("constraints","remove",mode="before")
    @classmethod
    def empty_list(cls,value):
        return [] if value is None else value

    @field_validator("population","population_evidence",mode="before")
    @classmethod
    def empty_string(cls,value):
        return "" if value is None else value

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
    semantic: SemanticScope | None = None
    context_turn: int | None = Field(default=None,ge=1)
    recall: bool = False
    retry_topic: bool = False
    request_context: bool = False
    execution_mode: Literal["direct","independent","policy_first"] = "direct"
    export_requested: bool = False

    @field_validator("db_question", "doc_question", "clarification", "reply", mode="before")
    @classmethod
    def empty_optional_text(cls, value):
        return "" if value is None else value

    @field_validator("report_format", mode="before")
    @classmethod
    def default_format(cls, value):
        return "table" if value in (None, "") else value

    @field_validator("execution_mode", mode="before")
    @classmethod
    def default_mode(cls,value):
        return "direct" if value is None else value

    @field_validator("entities", mode="before")
    @classmethod
    def default_entities(cls, value):
        return [] if value is None else value

    @field_validator("followup", "recall", "retry_topic", "request_context", "export_requested", mode="before")
    @classmethod
    def default_followup(cls, value):
        return False if value is None else value

class Memory(TypedDict,total=False):
    active: dict
    pending: str
    pending_scope: dict
    recent: list[dict]
    turn_count: int
    history: list[dict]
    topics: list[dict]
    failed_topic: dict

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
    execution_plan: dict
    intent_audit: dict
    policy_rule: dict
    hybrid_assurance: dict
    workflow_cursor: int
    halt_pipeline: bool
    reference_date: str
