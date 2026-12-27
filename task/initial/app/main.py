"""FastAPI application entry point."""
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import config
from .db import Base, engine, get_query_count, reset_query_count
from .routers import auth as auth_router
from .routers import orders as orders_router
from .routers import warehouses as warehouses_router

app = FastAPI(title="Dispatch Desk API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def query_count_header(request: Request, call_next):
    reset_query_count()
    response = await call_next(request)
    response.headers[config.QUERY_COUNT_HEADER] = str(get_query_count())
    return response


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):  # noqa: ANN001
    return JSONResponse(status_code=500, content={"detail": "internal error"})


app.include_router(auth_router.router)
app.include_router(orders_router.router)
app.include_router(warehouses_router.router)


def create_all() -> None:
    Base.metadata.create_all(bind=engine)
