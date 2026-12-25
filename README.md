# Second Brain

Second Brain is a personal library and source-grounded chat workspace. Save a note, PDF, Markdown file, or public article. Once a source is ready, ask a question and open the citations to inspect the supporting passages. The guest workspace includes four sample sources.

## Run with Docker

Docker Compose runs Next.js, FastAPI, a separate ingestion worker, PostgreSQL with pgvector, Redis, and S3-compatible object storage.

```sh
docker compose up --build -d
```

Open [http://localhost:3000](http://localhost:3000). Create an account with **Add source** to start a personal library. The Compose defaults are for local use. Set `WEB_PORT` to change the published port.

## Run directly

Use Python 3.12 and Node.js 22 or 24. In the project directory, start the API and embedded ingestion worker.

```powershell
uv venv --python 3.12
uv pip install -r api/requirements.txt
.venv/Scripts/python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

In a second terminal, run the frontend.

```sh
cd web
npm ci
npm run dev
```

On macOS or Linux, run `.venv/bin/python` in place of the Windows Python path. Direct mode stores data in `data/` using SQLite and local files. The default answer mode uses excerpts and requires no model downloads or API keys.

## Model configuration

Copy `.env.example` to `.env` for Compose. In direct mode, export the desired variables in the API process environment.

| Mode | Embedding and generation |
| --- | --- |
| `local` | Local lexical embeddings and cited excerpts. Works offline. |
| `ollama` | Self-hosted Ollama generation and a 768-dimensional embedding model. Pull `OLLAMA_MODEL` and `OLLAMA_EMBED_MODEL` first. |
| `gemini` | Gemini embeddings and streamed answers. Set `GEMINI_API_KEY`, and configure the primary and fallback generation models as needed. Source text is sent to Google at indexing and answer time. |

Gemini retrieval uses the separate document and query formats described in the official embedding guide. [Gemini embeddings documentation](https://aistudio.google.com/docs/embeddings)

An index stores its embedding model on every chunk. Reindex sources after switching embedding models. Use an isolated database and a representative source set to evaluate a new model before switching a deployed instance. Full-text search combines with vector ranking, relevance reranking, and per-source limits. Date summaries read the matching chunks in order and stream summaries in batches.

## API and verification

The API supports account creation, sign-in, document upload and pagination, job status, reindexing, deletion, feedback, and SSE queries. In direct mode, open [API documentation](http://127.0.0.1:8000/docs). The query stream emits `metadata`, `token`, and `done` events, or an `error` event on failure.

```powershell
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

CI runs the backend tests, fixed 60-question evaluation, frontend production build, and an end-to-end Compose smoke test. The evaluation checks recall@6, mean reciprocal rank, expected facts in cited excerpts, and abstention in local mode. It tests a fixed synthetic library and provides a starting baseline for provider and corpus evaluations.

PDFs require a text layer. Scanned PDFs can be uploaded after OCR. Files are limited to 10 MB and PDFs to 150 pages. Bookmarks must point to a publicly reachable HTML article.

## Deploy and operate

Use a private network for services and terminate HTTPS at a reverse proxy in front of Next.js. Set `APP_ENV=production`, a random `APP_SECRET`, `COOKIE_SECURE=1`, and an allow-list of actual browser origins. Use nondefault database and object-storage credentials. Allow streaming responses through the proxy with buffering disabled. Keep `/metrics` and the API management endpoints on the private network. Deploy the API and worker with identical database, storage, and model settings. Run a single embedded worker only in direct local mode.

`/health` reports API liveness and `/ready` checks the storage dependencies. `/metrics` exposes request rate, time to response, time to first token, queue depth, provider token counts, and fallback attempts. Set `OTEL_EXPORTER_OTLP_ENDPOINT` to export API, retrieval, and ingestion spans to an OTLP HTTP collector. Use the request ID and job ID to correlate structured logs. Job state is durable in PostgreSQL, and workers recover eligible jobs if a Redis notification is lost.

### Backup and restore

Use a maintenance window. Stop the web and worker services before taking a paired database and object snapshot. Keep the backup and the deployment secrets in protected storage. Choose a fresh archive path for each snapshot.

```sh
docker compose stop web worker
docker compose exec -T db pg_dump -U brain -d brain -Fc -f /tmp/brain.dump
docker compose exec -T api python -m api.object_backup snapshot /tmp/brain-objects.zip
docker compose cp db:/tmp/brain.dump ./brain.dump
docker compose cp api:/tmp/brain-objects.zip ./brain-objects.zip
docker compose start worker web
```

Use a new Compose project, empty database, and separate object bucket for a restore rehearsal. Start only the database, Redis, and storage, then initialize the bucket and restore the data before starting the API and worker. The paths below assume the rehearsal project is already selected through `COMPOSE_PROJECT_NAME` and its object bucket is empty.

```sh
docker compose up -d db redis storage
docker compose run --rm bucket
docker compose cp ./brain.dump db:/tmp/brain.dump
docker compose exec -T db pg_restore -U brain -d brain --exit-on-error /tmp/brain.dump
docker compose run --rm --no-deps -v "${PWD}:/backup:ro" api python -m api.object_backup restore /backup/brain-objects.zip
docker compose run --rm --no-deps -v "${PWD}:/backup:ro" api python -m api.object_backup verify /backup/brain-objects.zip
docker compose up -d
```

Sign in to the restored workspace, check the document count, and run a known cited query. For an application rollback, retain the previous API, worker, and web images and a matching data snapshot. Roll back the images together and rehearse the procedure with the intended deployment configuration.
