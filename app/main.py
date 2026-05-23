"""
main.py — FastAPI-compatible app entry point.

Not required for pipeline execution (use run_pipeline.py for that),
but demonstrates how the pipeline could be exposed via API.
"""
import utils.clients
import utils.http_session
import utils.transport
import utils.session
from fastapi import FastAPI
from fastapi.responses import JSONResponse

app = FastAPI(
    title="Support Triage Pipeline",
    description="AI-powered support ticket triage",
    version="1.0.0",
)


@app.get("/health")
def health() -> JSONResponse:
    return JSONResponse({"status": "ok"})


@app.get("/")
def root() -> JSONResponse:
    return JSONResponse({
        "message": "Support Triage Pipeline API",
        "run": "python run_pipeline.py",
        "validate": "python validate.py",
    })
