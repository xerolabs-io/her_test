from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core import settings
from app.routes import router as apiRouter
from app.core import limiter
from app.db import get_db, init_db
from app.firebase import init_firebase
import firebase_admin

# BASE_DIR = Path(__file__).resolve().parent.parent
# STATIC_DIR = BASE_DIR / "static"
# FRONTEND_DIR = BASE_DIR / "frontend"

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    init_firebase()
    yield

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
    lifespan=lifespan,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
    allow_headers=["Content-Type", "Authorization"]
)

#API ROUTES
app.include_router(apiRouter)

@app.get("/api/health")
@app.head("/api/health", include_in_schema=False) # for up-time-robot, can be removed later
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service Unavailable",
        )
    return {
        "status": "ok",
        "database": "connected",
        "app": settings.APP_NAME,
        "firebase": "initialized" if firebase_admin._apps else "not_initialized",
        "version": settings.APP_VERSION,
        "environment": settings.APP_ENV,
    }

# #LOGO
# @app.get("/favicon.ico", include_in_schema=False)
# def favicon():
#     return FileResponse(STATIC_DIR / "her_logo.png", media_type="image/png")
#
# app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
# app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")