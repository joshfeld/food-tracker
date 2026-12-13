from __future__ import annotations

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.routers import foods, google, history, log, pages, recipes, targets, weight


def create_app() -> FastAPI:
    app = FastAPI(title="Food Tracker")
    app.mount("/static", StaticFiles(directory="app/static"), name="static")
    app.include_router(pages.router)
    app.include_router(foods.router)
    app.include_router(recipes.router)
    app.include_router(log.router)
    app.include_router(targets.router)
    app.include_router(weight.router)
    app.include_router(history.router)
    app.include_router(google.router)
    return app


app = create_app()
