"""HTTP routes. Each one checks the session, then hands over to the service."""

from datetime import date
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg import OperationalError

from . import contracts as c
from .config import get_settings
from .errors import AppError
from .service import MAX_RESUME_BYTES, Service, get_service

ERRORS = {
    code: {"model": c.ErrorResponse} for code in (400, 401, 404, 409, 413, 422, 429, 502, 503)
}

app = FastAPI(
    title="ProofPath API",
    version="0.1.0",
    description="Checks claimed skills against public code and plans what is missing.",
    responses=ERRORS,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().origins,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

bearer = HTTPBearer(auto_error=False, description="The session_token from POST /journeys")
Svc = Annotated[Service, Depends(get_service)]


def journey_id(
    svc: Svc, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
) -> str:
    return svc.authenticate(credentials.credentials if credentials else "")


JourneyId = Annotated[str, Depends(journey_id)]


def _error(status: int, code: str, message: str, retryable: bool) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message, "retryable": retryable}}, status
    )


@app.exception_handler(AppError)
def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
    return _error(exc.status, exc.code, exc.message, exc.retryable)


@app.exception_handler(RequestValidationError)
def handle_invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
    # Name the field but never echo the value: it may be resume text.
    first = exc.errors()[0]
    field = ".".join(str(p) for p in first["loc"] if p not in ("body", "query", "path"))
    return _error(422, "invalid_input", f"{field or 'Request'}: {first['msg']}", False)


@app.exception_handler(OperationalError)
def handle_database_down(_: Request, __: OperationalError) -> JSONResponse:
    message = "We can't reach our database. Try again in a minute."
    return _error(503, "database_unavailable", message, True)


@app.exception_handler(Exception)
def handle_unexpected(_: Request, __: Exception) -> JSONResponse:
    # Starlette logs the traceback. The user gets nothing internal.
    return _error(500, "internal_error", "Something went wrong on our side. Try again.", True)


@app.get("/healthz", tags=["system"])
def healthz() -> dict[str, Literal["ok"]]:
    return {"status": "ok"}


@app.post("/journeys", status_code=201, tags=["journey"])
def create_journey(
    svc: Svc,
    github_username: Annotated[str, Form(max_length=100)],
    hours_per_week: Annotated[int, Form(ge=1, le=60)],
    deadline: Annotated[date, Form()],
    role: Annotated[c.Role, Form()] = "custom",
    job_description: Annotated[str, Form(max_length=20_000)] = "",
    resume_text: Annotated[
        str, Form(max_length=40_000, description="Use when the PDF has no readable text")
    ] = "",
    resume: Annotated[UploadFile | None, File(description="PDF, up to 4 MB and 10 pages")] = None,
) -> c.JourneyCreated:
    """Start a journey. Send a job description, or pick a preset role. A job description wins."""
    pdf = resume.file.read(MAX_RESUME_BYTES + 1) if resume and resume.filename else None
    return svc.create_journey(
        github_username=github_username,
        hours_per_week=hours_per_week,
        deadline=deadline,
        role=role,
        job_description=job_description,
        resume_text=resume_text,
        resume_pdf=pdf,
    )


@app.get("/journeys/current", tags=["journey"])
def get_journey(svc: Svc, jid: JourneyId) -> c.Journey:
    """Everything needed to draw any screen."""
    return svc.get_journey(jid)


@app.delete("/journeys/current", status_code=204, tags=["journey"])
def delete_journey(svc: Svc, jid: JourneyId) -> Response:
    """Delete all of this user's data. Cannot be undone."""
    svc.delete_journey(jid)
    return Response(status_code=204)


@app.get("/journeys/current/report", tags=["journey"])
def get_report(svc: Svc, jid: JourneyId) -> c.Report:
    return svc.report(jid)


@app.post("/agent/profile", tags=["agents"])
def run_profile(svc: Svc, jid: JourneyId) -> c.ProfileResult:
    """Scan GitHub and build the skill map. Can take over a minute on a large account."""
    return svc.profile(jid)


@app.post("/agent/gaps", tags=["agents"])
def run_gaps(svc: Svc, jid: JourneyId) -> c.GapResult:
    return svc.gaps(jid)


@app.post("/agent/plan", tags=["agents"])
def run_plan(svc: Svc, jid: JourneyId) -> c.Plan:
    """Build the weekly plan. Calling it again replaces the plan with a new version."""
    return svc.plan(jid)


@app.post("/agent/quiz", tags=["agents"])
def create_quiz(svc: Svc, jid: JourneyId, body: c.QuizRequest) -> c.Quiz:
    return svc.create_quiz(jid, body.objective_id)


@app.post("/agent/quiz/{quiz_id}/grade", tags=["agents"])
def grade_quiz(svc: Svc, jid: JourneyId, quiz_id: str, body: c.GradeRequest) -> c.GradeResponse:
    """Grade a quiz once. Wrong answers add a review session to the plan."""
    return svc.grade_quiz(jid, quiz_id, body.answers)


@app.post("/agent/rescan", tags=["agents"])
def rescan(svc: Svc, jid: JourneyId) -> c.RescanResult:
    """The 'Check my progress' button. Reads only repos that changed since the last scan."""
    return svc.rescan(jid)


@app.post("/agent/chat", tags=["agents"])
def chat(svc: Svc, jid: JourneyId, body: c.ChatRequest) -> c.ChatAnswer:
    return svc.chat(jid, body.message)
