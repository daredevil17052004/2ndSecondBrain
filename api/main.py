import asyncio
import hashlib
import json
import logging
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Cookie, Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from itsdangerous import BadSignature, URLSafeTimedSerializer
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from opentelemetry.propagate import extract
from opentelemetry.trace import SpanKind, set_span_in_context
from pwdlib import PasswordHash
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError

from . import store
from .ingest import MAX_UPLOAD, public_url, run_worker
from .models import EMBED_MODEL, MODE, PROMPT_VERSION, generate
from .search import retrieve
from .telemetry import configure_tracing, tracer

logging.basicConfig(level=logging.INFO, format="%(message)s")
# HTTP request URLs can contain provider or object-storage identifiers.
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("brain")
configure_tracing("second-brain-api")
documents, jobs, users = store.documents, store.jobs, store.users
requests = Counter("brain_requests", "HTTP requests", ["method", "route", "status"])
latency = Histogram("brain_http_seconds", "HTTP request time to response headers", ["route"])
first_token = Histogram("brain_first_token_seconds", "Time from query to first answer token")
query_errors = Counter("brain_query_errors", "Streaming query failures")
queue_depth = Gauge("brain_queue_depth", "Ingestion jobs waiting for a worker")
secret = os.getenv("APP_SECRET")
if os.getenv("APP_ENV") == "production" and (not secret or len(secret) < 32 or
        secret in {"local-compose-change-before-deploy", "replace-with-a-long-random-secret"}):
    raise RuntimeError("Set a production APP_SECRET containing at least 32 random characters.")
if not secret:
    secret_file = store.DATA / "session.secret"
    try:
        with secret_file.open("x", encoding="utf-8") as handle:
            handle.write(secrets.token_urlsafe(48))
    except FileExistsError:
        pass
    secret = secret_file.read_text(encoding="utf-8")
tokens = URLSafeTimedSerializer(secret, salt="second-brain-session-v1")
passwords = PasswordHash.recommended()
dummy_password = passwords.hash(secrets.token_urlsafe(32))
SESSION_SECONDS = 60 * 30
secure_cookie = os.getenv("COOKIE_SECURE", "0") == "1"
local_limits = defaultdict(deque)
limit_lock = threading.Lock()


def event_log(event, **fields):
    log.info(json.dumps({"event": event, **fields}, default=str))


@asynccontextmanager
async def lifespan(_app):
    await asyncio.to_thread(store.init)
    task = asyncio.create_task(run_worker()) if os.getenv("EMBEDDED_WORKER", "1") == "1" else None
    yield
    if task:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="Second Brain", lifespan=lifespan)
origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",")
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True,
                   allow_methods=["GET", "POST", "DELETE"], allow_headers=["Content-Type", "Authorization"])


class LimitUploadBody:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] != "/v1/documents" or scope["method"] != "POST":
            return await self.app(scope, receive, send)
        size = 0

        async def receive_bounded():
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > MAX_UPLOAD + 65536:
                raise HTTPException(413, "Upload exceeds 10 MB.")
            return message

        return await self.app(scope, receive_bounded, send)


app.add_middleware(LimitUploadBody)


@app.middleware("http")
async def observe(request: Request, call_next):
    started = time.monotonic()
    request.state.id = str(uuid4())
    origin = request.headers.get("origin")
    if request.method in ("POST", "DELETE") and origin and origin not in origins:
        return Response("Origin not allowed", status_code=403)
    if request.url.path == "/v1/documents" and request.method == "POST":
        length = request.headers.get("content-length")
        if length and int(length) > MAX_UPLOAD + 65536:
            return Response("Upload exceeds 10 MB", status_code=413)
    with tracer.start_as_current_span(request.method, context=extract(dict(request.headers)),
                                      kind=SpanKind.SERVER, record_exception=False) as span:
        request.state.trace_context = set_span_in_context(span)
        response = await call_next(request)
        route = getattr(request.scope.get("route"), "path", "unmatched")
        span.update_name(f"{request.method} {route}")
        span.set_attribute("http.response.status_code", response.status_code)
        span.set_attribute("app.request_id", request.state.id)
    requests.labels(request.method, route, response.status_code).inc()
    latency.labels(route).observe(time.monotonic() - started)
    response.headers["X-Request-ID"] = request.state.id
    if request.url.path.startswith("/v1/"):
        response.headers["Cache-Control"] = "no-store"
        event_log("http", request_id=request.state.id, method=request.method, route=route, status=response.status_code)
    return response


def limit(key, maximum, period=60):
    now = int(time.time())
    if store.redis:
        slot = f"brain:limit:{key}:{now//period}"
        with store.redis.pipeline() as pipe:
            count, _ = pipe.incr(slot).expire(slot, period).execute()
    else:
        with limit_lock:
            if len(local_limits) > 10000:
                for stale in [key for key, hits in local_limits.items() if hits[-1] <= now-600]:
                    local_limits.pop(stale, None)
            hits = local_limits[key]
            while hits and hits[0] <= now-period:
                hits.popleft()
            hits.append(now)
            count = len(hits)
    if count > maximum:
        raise HTTPException(429, "Too many requests. Try again shortly.", headers={"Retry-After": str(period)})


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value):
        value = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid email address.")
        return value


class Registration(Credentials):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        if not value.strip():
            raise ValueError("Enter your name.")
        return value.strip()


def session(response, user):
    response.set_cookie("brain_session", tokens.dumps(user["id"]), max_age=SESSION_SECONDS,
                        httponly=True, secure=secure_cookie, samesite="lax", path="/")
    return {"id": user["id"], "name": user["name"], "email": user["email"], "model_mode": MODE}


def current_user(request: Request, brain_session: str | None = Cookie(default=None)):
    header = request.headers.get("Authorization", "")
    token = header[7:] if header.startswith("Bearer ") else brain_session
    try:
        user_id = tokens.loads(token or "", max_age=SESSION_SECONDS)
    except BadSignature:
        raise HTTPException(401, "Sign in to continue.") from None
    with store.engine.connect() as db:
        user = db.execute(select(users.c.id, users.c.name, users.c.email)
                          .where(users.c.id == user_id)).mappings().first()
    if not user:
        raise HTTPException(401, "Sign in to continue.")
    return user


User = Annotated[dict, Depends(current_user)]


@app.post("/v1/auth/register", status_code=201)
def register(data: Registration, request: Request, response: Response):
    limit(f"register:{request.client.host}", 8, 300)
    user = dict(id=str(uuid4()), name=data.name, email=data.email, password=passwords.hash(data.password))
    try:
        with store.engine.begin() as db:
            db.execute(users.insert().values(**user))
    except IntegrityError:
        raise HTTPException(409, "An account with that email already exists.") from None
    return session(response, user)


@app.post("/v1/auth/login")
def login(data: Credentials, request: Request, response: Response):
    limit(f"login:{request.client.host}", 15, 300)
    limit(f"login-email:{data.email}", 8, 300)
    with store.engine.connect() as db:
        user = db.execute(select(users).where(users.c.email == data.email)).mappings().first()
    if not passwords.verify(data.password, user["password"] if user else dummy_password) or not user:
        raise HTTPException(401, "The email or password is incorrect.")
    return session(response, user)


@app.post("/v1/auth/logout")
def logout(response: Response):
    response.delete_cookie("brain_session", path="/", httponly=True, secure=secure_cookie, samesite="lax")
    return {"ok": True}


@app.get("/v1/me")
def whoami(user: User, response: Response):
    return session(response, user)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready():
    try:
        with store.engine.connect() as db:
            db.execute(select(jobs.c.id).limit(1))
        if store.redis:
            store.redis.ping()
        if store.s3:
            store.s3.head_bucket(Bucket=store.bucket)
    except Exception:
        raise HTTPException(503, "A storage service is unavailable.") from None
    return {"status": "ready"}


@app.get("/metrics")
def metrics():
    with store.engine.connect() as db:
        queue_depth.set(db.scalar(select(func.count()).select_from(jobs).where(jobs.c.state == "queued")))
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/v1/documents", status_code=202)
def upload(user: User, title: str = Form(default="", max_length=250),
           source_date: str = Form(default="", max_length=40),
           note: str = Form(default="", max_length=100000),
           url: str = Form(default="", max_length=2048), file: UploadFile | None = File(default=None)):
    limit(f"upload:{user['id']}", 20)
    title, url, note = title.strip(), url.strip(), note.strip()
    if sum([bool(file), bool(note), bool(url)]) != 1:
        raise HTTPException(422, "Provide exactly one file, note, or bookmark.")
    try:
        date = datetime.fromisoformat(source_date) if source_date else None
        if date:
            date = date.astimezone(timezone.utc) if date.tzinfo else date.replace(tzinfo=timezone.utc)
        if file:
            filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
            suffix = filename.rsplit(".", 1)[-1].lower()
            if suffix not in ("txt", "md", "markdown", "pdf"):
                raise ValueError("Choose a PDF, Markdown, or text file.")
            content = file.file.read(MAX_UPLOAD + 1)
            if not content:
                raise ValueError("The file is empty.")
            if len(content) > MAX_UPLOAD:
                raise HTTPException(413, "The file exceeds the 10 MB limit.")
            kind = "pdf" if suffix == "pdf" else "markdown"
            if kind == "pdf" and not content.startswith(b"%PDF-"):
                raise ValueError("The selected file is not a valid PDF.")
            title = title or filename.rsplit(".", 1)[0] or "Untitled document"
        elif url:
            parsed, _ = public_url(url)
            content, kind, title = url.encode(), "bookmark", title or parsed.hostname
        else:
            content, kind, title = note.encode(), "note", title or "Untitled note"
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    digest = hashlib.sha256(content).hexdigest()
    doc_id, job_id = str(uuid4()), str(uuid4())
    existing_query = (select(documents.c.id.label("document_id"), jobs.c.id.label("job_id"),
                             jobs.c.state, documents.c.title).join(jobs)
                      .where(documents.c.user_id == user["id"], documents.c.type == kind,
                             documents.c.content_hash == digest))
    wrote = False
    try:
        with store.engine.begin() as db:
            existing = db.execute(existing_query).mappings().first()
            if existing:
                return dict(existing)
            db.execute(documents.insert().values(id=doc_id, user_id=user["id"], type=kind, title=title[:250],
                      storage_key=doc_id, content_hash=digest, source_date=date, url=url or None, status="queued"))
            db.execute(jobs.insert().values(id=job_id, document_id=doc_id, state="queued"))
            if not url:
                store.write_object(doc_id, content)
                wrote = True
    except IntegrityError:
        if wrote:
            store.delete_object(doc_id)
        with store.engine.connect() as db:
            return dict(db.execute(existing_query).mappings().one())
    except Exception:
        if wrote:
            store.delete_object(doc_id)
        raise
    try:
        store.wake(job_id)
    except Exception:
        event_log("queue_notify_failed", job_id=job_id)
    return {"document_id": doc_id, "job_id": job_id, "state": "queued", "title": title[:250]}


@app.get("/v1/documents")
def list_documents(user: User, offset: int = 0, limit: int = 50):
    limit = min(max(limit, 1), 100)
    offset = max(offset, 0)
    cols = [documents.c[name] for name in ("id", "type", "title", "url", "source_date", "ingested_at", "status")]
    owner = documents.c.user_id == user["id"]
    with store.engine.connect() as db:
        total = db.scalar(select(func.count()).select_from(documents).where(owner))
        rows = db.execute(select(*cols, jobs.c.id.label("job_id"), jobs.c.last_error)
                          .outerjoin(jobs).where(owner).order_by(documents.c.ingested_at.desc(), documents.c.id)
                          .offset(offset).limit(limit)).mappings()
        return {"items": [dict(row) for row in rows], "total": total, "offset": offset}


@app.get("/v1/documents/{document_id}")
def get_document(document_id: UUID, user: User):
    with store.engine.connect() as db:
        doc = db.execute(select(documents).where(documents.c.id == str(document_id),
                         documents.c.user_id == user["id"])).mappings().first()
        if not doc:
            raise HTTPException(404, "Document not found.")
        excerpts = db.execute(select(store.chunks.c.text, store.chunks.c.heading, store.chunks.c.page)
                              .where(store.chunks.c.document_id == doc["id"])
                              .order_by(store.chunks.c.position).limit(12)).mappings()
        return {"id": doc["id"], "title": doc["title"], "type": doc["type"], "status": doc["status"],
                "url": doc["url"], "excerpts": [dict(row) for row in excerpts]}


@app.get("/v1/jobs/{job_id}")
def get_job(job_id: UUID, user: User):
    with store.engine.connect() as db:
        job = db.execute(select(jobs.c.id, jobs.c.document_id, jobs.c.state, jobs.c.attempts, jobs.c.last_error)
                         .join(documents).where(jobs.c.id == str(job_id), documents.c.user_id == user["id"])).mappings().first()
    if not job:
        raise HTTPException(404, "Job not found.")
    return dict(job)


@app.post("/v1/documents/{document_id}/reindex", status_code=202)
def reindex(document_id: UUID, user: User):
    limit(f"upload:{user['id']}", 20)
    with store.engine.begin() as db:
        result = db.execute(select(jobs.c.id, jobs.c.state, documents.c.title)
                            .join(documents).where(documents.c.id == str(document_id),
                            documents.c.user_id == user["id"]).with_for_update(of=jobs)).mappings().first()
        if not result:
            raise HTTPException(404, "Document not found.")
        if result["state"] not in ("ready", "failed"):
            raise HTTPException(409, "This source already has an active job.")
        db.execute(jobs.update().where(jobs.c.id == result["id"])
                   .values(state="queued", attempts=0, available_at=store.now(), run_id=None, last_error=None))
        db.execute(documents.update().where(documents.c.id == str(document_id)).values(status="queued"))
    try:
        store.wake(result["id"])
    except Exception:
        event_log("queue_notify_failed", job_id=result["id"])
    return {"job_id": result["id"], "document_id": str(document_id), "title": result["title"], "state": "queued"}


@app.delete("/v1/documents/{document_id}", status_code=204)
def remove_document(document_id: UUID, user: User):
    owner = (documents.c.id == str(document_id), documents.c.user_id == user["id"])
    with store.engine.begin() as db:
        job = db.execute(select(jobs.c.id).join(documents).where(*owner)
                         .with_for_update(of=jobs)).first()
        doc = db.execute(select(documents.c.storage_key).where(*owner)).first()
        if not doc:
            raise HTTPException(404, "Document not found.")
        if job:
            db.execute(jobs.update().where(jobs.c.id == job[0]).values(state="deleting", run_id=None))
        db.execute(documents.update().where(*owner).values(status="deleting"))
    store.delete_object(doc[0])
    with store.engine.begin() as db:
        db.execute(delete(store.chunks).where(store.chunks.c.document_id == str(document_id)))
        db.execute(delete(jobs).where(jobs.c.document_id == str(document_id)))
        db.execute(delete(documents).where(*owner))
    return Response(status_code=204)


class Question(BaseModel):
    question: str = Field(min_length=2, max_length=4000)
    timezone: str = Field(default="UTC", max_length=100)
    type: Literal["markdown", "note", "pdf", "bookmark"] | None = None
    previous_question: str | None = Field(default=None, max_length=4000)

    @field_validator("timezone")
    @classmethod
    def valid_zone(cls, value):
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as error:
            raise ValueError("Choose a valid IANA timezone.") from error
        return value


def sse(event, data):
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.post("/v1/query")
async def query(data: Question, user: User, request: Request):
    await asyncio.to_thread(limit, f"query:{user['id']}", 25)
    request_id = request.state.id
    started = time.monotonic()

    async def stream():
        try:
            with tracer.start_as_current_span("brain.retrieve", record_exception=False, context=request.state.trace_context,
                                              attributes={"app.request_id": request_id}):
                sources, overview = await retrieve(user["id"], data.question.strip(), data.timezone, data.type,
                                                   data.previous_question)
        except Exception as error:
            query_errors.inc()
            event_log("retrieval_error", request_id=request_id, exception=type(error).__name__)
            message = str(error) if type(error) is ValueError else "Search failed. Your filters were preserved."
            yield sse("error", {"message": message})
            return
        citations = [{**source, "text": source["text"][:620]} for source in sources]
        yield sse("metadata", {"request_id": request_id, "sources": citations, "mode": MODE})
        if not sources:
            yield sse("token", {"text": "I couldn’t find supporting material in your library for this question."})
            yield sse("done", {"abstained": True})
            return
        sent = False
        pending = ""
        answer_models = []
        try:
            for index in range(0, len(sources), 8):
                async for token in generate(data.question, sources[index:index+8], overview, answer_models):
                    pending += token
                    last_open = pending.rfind("[")
                    boundary = last_open if last_open > pending.rfind("]") and len(pending) - last_open < 12 else len(pending)
                    stable, pending = pending[:boundary], pending[boundary:]
                    stable = re.sub(r"\[(\d+)\]", lambda match: match[0] if 1 <= int(match[1]) <= len(sources) else "", stable)
                    if stable:
                        if not sent:
                            first_token.observe(time.monotonic() - started)
                            sent = True
                        yield sse("token", {"text": stable})
                if overview and index+8 < len(sources):
                    yield sse("token", {"text": "\n\n"})
            if pending and not re.fullmatch(r"\[\d*", pending):
                yield sse("token", {"text": pending})
            event_log("answer", request_id=request_id, embeddings=EMBED_MODEL, mode=MODE, model=answer_models[0] if answer_models else "local-excerpts",
                      prompt_version=PROMPT_VERSION, chunks=[source["id"] for source in sources])
            yield sse("done", {"abstained": False})
        except Exception as error:
            query_errors.inc()
            event_log("generation_error", request_id=request_id, exception=type(error).__name__)
            yield sse("error", {"message": "The answer provider was interrupted. Please try again."})

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"})


class Rating(BaseModel):
    request_id: UUID
    rating: Literal[-1, 1]


@app.post("/v1/feedback", status_code=204)
def rate(data: Rating, user: User):
    limit(f"feedback:{user['id']}", 30)
    try:
        with store.engine.begin() as db:
            db.execute(store.feedback.insert().values(id=str(uuid4()), user_id=user["id"],
                       request_id=str(data.request_id), rating=data.rating))
    except IntegrityError:
        with store.engine.begin() as db:
            db.execute(store.feedback.update().where(store.feedback.c.user_id == user["id"],
                       store.feedback.c.request_id == str(data.request_id)).values(rating=data.rating))
    return Response(status_code=204)
