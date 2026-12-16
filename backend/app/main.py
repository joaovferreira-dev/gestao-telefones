from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.db import Base, engine
from app.models import TelephonyRecord
from app.routers import auth, contacts, imports, dashboard, exports

# Apenas para bootstrap de desenvolvimento. Em produção, use migrações Alembic.
Base.metadata.create_all(bind=engine)

app = FastAPI(title=settings.app_name, version="0.1.0",
              description="API inicial do sistema de gestão de telefones.")

origins = [item.strip() for item in settings.cors_origins.split(",") if item.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True,
                   allow_methods=["GET", "POST", "PATCH"], allow_headers=["Authorization", "Content-Type"])

app.include_router(auth.router)
app.include_router(contacts.router)
app.include_router(imports.router)
app.include_router(dashboard.router)
app.include_router(exports.router)

@app.get("/health")
def health():
    return {"status": "ok", "environment": settings.environment}
