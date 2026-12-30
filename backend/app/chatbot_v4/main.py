"""Opt-in standalone FastAPI entry point; original app.main is untouched."""
from contextlib import asynccontextmanager
from fastapi import FastAPI,Request,Depends
from fastapi.responses import JSONResponse
from app.auth.router import router as auth_router
from app.auth.deps import CurrentUser,get_current_user
from app.core.errors import AppError
from app.workflows import memory as v3_memory
from .api import router

@asynccontextmanager
async def lifespan(app):
    v3_memory.get_checkpointer()
    yield

app=FastAPI(title="Security Operations Chatbot V4",version="0.4.0",lifespan=lifespan)
app.include_router(auth_router)
app.include_router(router)

@app.exception_handler(AppError)
async def app_error_handler(request:Request,exc:AppError):
    return JSONResponse(status_code=exc.status_code,content={"error":{"code":exc.code,"message":exc.message}})

@app.get("/health")
def health():
    return {"status":"ok"}

@app.get("/api/auth/me")
def me(user:CurrentUser=Depends(get_current_user)):
    return {"id":user.id,"email":user.email,"role":user.role.value}
