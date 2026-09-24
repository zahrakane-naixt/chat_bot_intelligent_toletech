from fastapi import FastAPI

from app.routers import chat

app = FastAPI(
    title="Toletech Chatbot API",
    description="Chatbot pour interroger les données des propriétaires (chambres froides).",
    version="0.1.0",
)

app.include_router(chat.router)


@app.get("/")
def root():
    return {"status": "ok", "service": "toletech-chatbot"}