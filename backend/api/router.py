from fastapi import APIRouter

from api.routes import agent, applications, auth, catalog, chat, documents, equivalences, health, interview_bank, interview_sessions, interviews, llm, qcm, search, sessions


api_router = APIRouter()
api_router.include_router(agent.router)
api_router.include_router(applications.router)
api_router.include_router(health.router)
api_router.include_router(interview_bank.router)
api_router.include_router(interview_sessions.router)
api_router.include_router(interviews.router)
api_router.include_router(auth.router)
api_router.include_router(catalog.router)
api_router.include_router(chat.router)
api_router.include_router(documents.router)
api_router.include_router(equivalences.router)
api_router.include_router(llm.router)
api_router.include_router(qcm.router)
api_router.include_router(search.router)
api_router.include_router(sessions.router)
