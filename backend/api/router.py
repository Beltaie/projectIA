from fastapi import APIRouter

from api.routes import agent, auth, catalog, chat, documents, health, llm, qcm, search, sessions


api_router = APIRouter()
api_router.include_router(agent.router)
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(catalog.router)
api_router.include_router(chat.router)
api_router.include_router(documents.router)
api_router.include_router(llm.router)
api_router.include_router(qcm.router)
api_router.include_router(search.router)
api_router.include_router(sessions.router)
