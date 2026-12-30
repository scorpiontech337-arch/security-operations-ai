"""Opt-in authenticated API; original FastAPI application remains unchanged."""
from functools import lru_cache
from uuid import UUID,uuid4
import hashlib
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,Field
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.auth.deps import CurrentUser,get_current_user
from app.database.session import get_db
from app.workflows import memory as v3_memory
from .graph import Chatbot
from .memory import owner_thread

router=APIRouter(prefix="/api/v4/chat",tags=["chat-v4"])

class Request(BaseModel):
    message: str=Field(min_length=1,max_length=4000,pattern=r"\S")
    thread_id: UUID | None=None

@lru_cache(maxsize=1)
def get_chatbot():
    if v3_memory._saver is None:
        raise HTTPException(status_code=503,detail="Chat checkpoint storage is not ready")
    return Chatbot(v3_memory._saver)

@router.post("")
def chat(payload:Request,user:CurrentUser=Depends(get_current_user),db:Session=Depends(get_db)):
    tid=payload.thread_id or uuid4()
    owner=owner_thread(user.id,user.role.value,user.business_user_id,tid)
    lock_id=int.from_bytes(hashlib.sha256(owner.encode()).digest()[:8],"big",signed=True)
    bot=get_chatbot()
    if not db.execute(text("SELECT pg_try_advisory_xact_lock(:key)"),{"key":lock_id}).scalar_one():
        db.rollback()
        raise HTTPException(status_code=409,detail="Another turn is running for this thread")
    try:
        result=bot.chat(user_id=user.id,role=user.role.value,business_user_id=user.business_user_id,thread_id=tid,question=payload.message)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
