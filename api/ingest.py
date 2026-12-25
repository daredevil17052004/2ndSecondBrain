import asyncio
import http.client
import io
import ipaddress
import logging
import re
import socket
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlsplit
from uuid import uuid4

import trafilatura
from pypdf import PdfReader
from sqlalchemy import and_, delete, select

from . import store
from .models import EMBED_MODEL, TemporaryModelError, embed
from .telemetry import tracer

MAX_UPLOAD = 10 * 1024 * 1024
MAX_WEB = 2 * 1024 * 1024
LOGGER = logging.getLogger("brain.ingestion")


def public_url(url):
    try:
        parsed = urlsplit(url)
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname or
                parsed.username or parsed.password or port not in (80, 443)):
            raise ValueError()
        return parsed, port
    except ValueError:
        raise ValueError("Enter a public HTTP or HTTPS article URL.") from None


def _resolve(parsed, port):
    try:
        addresses = socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)
    except OSError as error:
        raise ValueError("The article hostname could not be resolved.") from error
    if not addresses:
        raise ValueError("The article hostname could not be resolved.")
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_global or ip.is_multicast:
            raise ValueError("Bookmarks must point to a public address.")
    return addresses[0][4][0]


def fetch_article(url):
    for _ in range(5):
        parsed, port = public_url(url)
        ip = _resolve(parsed, port)
        connection_type = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        connection = connection_type(parsed.hostname, port=port, timeout=8)
        # Pin the checked address while preserving the original TLS hostname.
        connection._create_connection = lambda _address, *args, **kwargs: socket.create_connection((ip, port), *args, **kwargs)
        try:
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            connection.request("GET", path, headers={"Accept": "text/html", "User-Agent": "SecondBrain/1.0"})
            response = connection.getresponse()
            if response.status in (301, 302, 303, 307, 308) and response.getheader("Location"):
                url = urljoin(url, response.getheader("Location"))
                continue
            if response.status >= 500 or response.status == 429:
                raise OSError("Article temporarily unavailable")
            if response.status != 200 or "html" not in response.getheader("Content-Type", "").lower():
                raise ValueError("The bookmark did not return an HTML article.")
            deadline = time.monotonic() + 20
            body = bytearray()
            while len(body) <= MAX_WEB:
                if time.monotonic() > deadline:
                    raise TimeoutError("Article download timed out")
                block = response.read1(65536)
                if not block:
                    break
                body.extend(block)
            if len(body) > MAX_WEB:
                raise ValueError("The article exceeds the 2 MB download limit.")
            article = trafilatura.bare_extraction(bytes(body), url=url, include_comments=False,
                                               include_tables=True, favor_precision=True)
            if not article or not article.text.strip():
                raise ValueError("No article text could be extracted.")
            date = datetime.fromisoformat(article.date).replace(tzinfo=timezone.utc) if article.date else None
            return article.title, date, article.text, bytes(body)
        finally:
            connection.close()
    raise ValueError("The article has too many redirects.")


def sections(kind, raw):
    if kind == "pdf":
        pdf = PdfReader(io.BytesIO(raw))
        if pdf.is_encrypted or len(pdf.pages) > 150:
            raise ValueError("Upload an unlocked PDF with at most 150 pages.")
        pages = [(page.extract_text() or "").strip().splitlines() for page in pdf.pages]
        if not pages or any(not lines for lines in pages):
            raise ValueError("A PDF page has no readable text. Upload an OCR-processed copy.")
        repeated = Counter(line.strip() for lines in pages for line in set(lines[:2] + lines[-2:]) if line.strip())
        for page, lines in enumerate(pages, 1):
            edges = set(range(min(2, len(lines)))) | set(range(max(0, len(lines)-2), len(lines)))
            content = "\n".join(line for i, line in enumerate(lines)
                                if i not in edges or repeated[line.strip()] < max(3, len(pages) * .6))
            if content.strip():
                yield "", page, content
        return
    value = raw.decode("utf-8-sig")
    headings, body = [], []
    fence = None
    for line in value.splitlines():
        marker = re.match(r"^\s*(`{3,}|~{3,})", line)
        if marker:
            if not fence:
                fence = marker[1]
            elif marker[1].startswith(fence):
                fence = None
            body.append(line)
            continue
        heading = None if fence else re.match(r"^(#{1,6})\s+(.+)", line)
        if heading:
            if any(body):
                yield " / ".join(label for _, label in headings), None, "\n".join(body)
            level = len(heading[1])
            headings = [(depth, label) for depth, label in headings if depth < level]
            headings.append((level, heading[2].strip()))
            body = []
        else:
            body.append(line)
    if any(body):
        yield " / ".join(label for _, label in headings), None, "\n".join(body)


def chunk_text(kind, raw):
    for heading, page, content in sections(kind, raw):
        # Count long words as multiple approximate tokens and keep source formatting.
        tokens = list(re.finditer(r"\S{1,4}", content))
        start = 0
        while start < len(tokens):
            end = min(start + 430, len(tokens))
            if end < len(tokens):
                for boundary in ("\n\n", "\n", ". "):
                    for index in range(end - 1, start + 260, -1):
                        gap = content[tokens[index-1].end():tokens[index].start()]
                        if boundary in (content[tokens[index-1].end()-1:tokens[index].start()] if boundary == ". " else gap):
                            end = index
                            break
                    else:
                        continue
                    break
            yield {"heading": heading[:500], "page": page,
                   "text": content[tokens[start].start():tokens[end-1].end()]}
            if end == len(tokens):
                break
            start = end - 60


def claim():
    jobs = store.jobs
    with store.engine.begin() as db:
        eligible = and_(jobs.c.state.in_(["queued", "processing"]), jobs.c.available_at <= store.now())
        query = select(jobs).where(eligible).order_by(jobs.c.available_at).limit(1)
        job = db.execute(query.with_for_update(skip_locked=True) if store.POSTGRES else query).mappings().first()
        if not job:
            return None
        job = dict(job)
        if job["attempts"] >= 3:
            db.execute(jobs.update().where(jobs.c.id == job["id"]).values(state="failed", last_error="Worker did not complete the job."))
            db.execute(store.documents.update().where(store.documents.c.id == job["document_id"]).values(status="failed"))
            return None
        job["run_id"] = str(uuid4())
        job["attempts"] += 1
        result = db.execute(jobs.update().where(jobs.c.id == job["id"], eligible)
                            .values(state="processing", attempts=job["attempts"], run_id=job["run_id"],
                                    available_at=store.now() + timedelta(minutes=20)))
        if not result.rowcount:
            return None
        db.execute(store.documents.update().where(store.documents.c.id == job["document_id"]).values(status="processing"))
        return job


async def run_job(job):
    documents, jobs, chunks = store.documents, store.jobs, store.chunks
    with store.engine.connect() as db:
        doc = db.execute(select(documents).where(documents.c.id == job["document_id"])).mappings().first()
    if not doc:
        return
    values = {}
    try:
        original = None
        if doc["url"]:
            title, source_date, article, original = await asyncio.to_thread(fetch_article, doc["url"])
            raw = article.encode()
            if title and doc["title"] == urlsplit(doc["url"]).hostname:
                values["title"] = title[:250]
            if source_date and not doc["source_date"]:
                values["source_date"] = source_date
        else:
            raw = await asyncio.to_thread(store.read_object, doc["storage_key"])
        parts = await asyncio.to_thread(lambda: list(chunk_text(doc["type"], raw)))
        if not parts:
            raise ValueError("This document contains no searchable text.")
        if len(parts) > 1500:
            raise ValueError("This document is too long to index. Split it into smaller files.")
        vectors = await embed([f'{values.get("title", doc["title"])} / {p["heading"]}\n{p["text"]}' for p in parts])
        rows = [{**part, "position": index, "id": str(uuid4()), "user_id": doc["user_id"],
                 "document_id": doc["id"], "embedding": str(vector), "embed_model": EMBED_MODEL}
                for index, (part, vector) in enumerate(zip(parts, vectors, strict=True))]
        with store.engine.begin() as db:
            active = db.execute(select(jobs.c.id).where(jobs.c.id == job["id"],
                                jobs.c.run_id == job["run_id"]).with_for_update()).first()
            if not active:
                return
            if original is not None:
                store.write_object(doc["storage_key"], original)
            db.execute(delete(chunks).where(chunks.c.document_id == doc["id"]))
            db.execute(chunks.insert(), rows)
            db.execute(documents.update().where(documents.c.id == doc["id"]).values(status="ready", **values))
            db.execute(jobs.update().where(jobs.c.id == job["id"]).values(state="ready", last_error=None))
    except Exception as error:
        LOGGER.warning("ingestion_error job=%s exception=%s", job["id"], type(error).__name__)
        retry = isinstance(error, (OSError, TemporaryModelError)) and job["attempts"] < 3
        state = "queued" if retry else "failed"
        message = (str(error) if type(error) is ValueError else
                   "The file could not be indexed. Check the input and provider configuration.")
        with store.engine.begin() as db:
            changed = db.execute(jobs.update().where(jobs.c.id == job["id"], jobs.c.run_id == job["run_id"])
                                 .values(state=state, last_error=message[:300],
                                         available_at=store.now()+timedelta(seconds=3**job["attempts"])))
            if changed.rowcount:
                db.execute(documents.update().where(documents.c.id == doc["id"]).values(status=state))


async def run_worker():
    interval = .75 if not store.redis else 2
    while True:
        try:
            job = await asyncio.to_thread(claim)
            if job:
                with tracer.start_as_current_span("brain.ingest", record_exception=False,
                                                  attributes={"app.job_id": job["id"], "app.document_id": job["document_id"]}):
                    await run_job(job)
            elif store.redis:
                await asyncio.to_thread(store.redis.brpop, "second-brain:ingest", interval)
            else:
                await asyncio.sleep(interval)
        except Exception as error:
            LOGGER.error("worker_error exception=%s", type(error).__name__)
            await asyncio.sleep(3)
