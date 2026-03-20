# src/main.py
from fastapi import FastAPI

app = FastAPI(title="NEXUS", version="0.1.0")


@app.get("/health")
def health():
    return {"status": "ok", "version": "0.1.0"}
