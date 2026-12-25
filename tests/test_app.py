import asyncio
import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

workspace = tempfile.TemporaryDirectory()
os.environ["DATA_DIR"] = workspace.name
os.environ["MODEL_MODE"] = "local"
os.environ["EMBEDDED_WORKER"] = "1"
os.environ["APP_SECRET"] = "temporary-test-only-session-secret"

from api import store
from api.ingest import chunk_text, public_url
from api.main import app
from api.models import generate
from api.search import retrieve, time_range


def tearDownModule():
    store.engine.dispose()
    workspace.cleanup()


def account(client, email):
    response = client.post("/v1/auth/register", json={"email": email, "name": "Test User", "password": "test-password-123"})
    if response.status_code != 201:
        raise AssertionError(response.text)
    return client.cookies.get("brain_session")


def await_job(client, jid, headers=None):
    until = time.monotonic() + 12
    while time.monotonic() < until:
        response = client.get(f"/v1/jobs/{jid}", headers=headers)
        response.raise_for_status()
        job = response.json()
        if job["state"] in ("ready", "failed"):
            return job
        time.sleep(.2)
    raise AssertionError("Ingestion timed out")


def events(response):
    response.raise_for_status()
    return [(event.removeprefix("event: "), json.loads(data.removeprefix("data: ")))
            for block in response.text.strip().split("\n\n")
            for event, data in [block.splitlines()]]


class Dates(unittest.TestCase):
    def test_ranges_use_local_calendar(self):
        reference = datetime(2026, 6, 20, 22, 30, tzinfo=timezone.utc)
        self.assertEqual(time_range("yesterday", "Asia/Kolkata", reference)[1:],
                         (datetime(2026, 6, 19, 18, 30, tzinfo=timezone.utc),
                          datetime(2026, 6, 20, 18, 30, tzinfo=timezone.utc)))
        self.assertEqual(time_range("Summarize last month", "UTC", reference)[1].month, 5)
        self.assertEqual(time_range("Who may attend?", "UTC", reference), ("Who may attend?", None, None))
        self.assertEqual(time_range("What happened in May?", "UTC", reference)[1].month, 5)
        self.assertEqual(time_range("Summarize last quarter", "UTC", reference)[1:],
                         (datetime(2026, 1, 1, tzinfo=timezone.utc), datetime(2026, 4, 1, tzinfo=timezone.utc)))
        self.assertEqual(time_range("Summarize the past 3 days", "UTC", reference)[1].day, 18)
        with self.assertRaises(ValueError):
            time_range("from 2026-06-19 to 2026-06-18", "UTC", reference)

    def test_bookmark_policy_and_chunking(self):
        with self.assertRaises(ValueError):
            public_url("file:///notes.txt")
        chunks = list(chunk_text("note", ("# Outline\n" + "chunk " * 1200 + "\n## Part\nshort text").encode()))
        self.assertGreater(len(chunks), 3)
        self.assertEqual(chunks[-1]["heading"], "Outline / Part")
        self.assertTrue(all(len(chunk["text"]) < 2100 for chunk in chunks))


class App(unittest.TestCase):
    def test_ingestion_idempotency_stream_and_isolation(self):
        with TestClient(app) as client:
            self.assertEqual(client.get("/v1/documents").status_code, 401)
            token = account(client, "alice@example.test")
            alice = {"Authorization": f"Bearer {token}"}
            self.assertEqual(client.post("/v1/auth/logout").status_code, 200)
            bob = {"Authorization": f"Bearer {account(client, 'bob@example.test')}"}
            data = {"title": "Ravenswood register", "note": "# Ledger\nThe Ravenswood voucher value is 380 dollars.",
                    "source_date": "2026-06-18"}
            response = client.post("/v1/documents", data=data, headers=alice)
            self.assertEqual(response.status_code, 202, response.text)
            doc = response.json()
            duplicate = client.post("/v1/documents", data=data, headers=alice).json()
            self.assertEqual(doc["document_id"], duplicate["document_id"])
            uploaded = client.post("/v1/documents", files={"file": ("policy.md", "# Policy\nOperations use the east gate.")}, headers=alice)
            self.assertEqual(uploaded.status_code, 202, uploaded.text)
            self.assertEqual(await_job(client, uploaded.json()["job_id"], alice)["state"], "ready")
            self.assertEqual(await_job(client, doc["job_id"], alice)["state"], "ready")
            self.assertEqual(client.get("/v1/documents", headers=bob).json()["total"], 0)
            self.assertEqual(client.get(f"/v1/jobs/{doc['job_id']}", headers=bob).status_code, 404)
            self.assertEqual(client.delete(f"/v1/documents/{doc['document_id']}", headers=bob).status_code, 404)
            query = {"question": "What is the Ravenswood voucher value?", "timezone": "UTC"}
            answer = events(client.post("/v1/query", json=query, headers=alice))
            self.assertEqual(answer[0][1]["sources"][0]["document_id"], doc["document_id"])
            self.assertIn("380 dollars", "".join(data["text"] for event, data in answer if event == "token"))
            self.assertEqual(answer[-1][0], "done")
            self.assertEqual(events(client.post("/v1/query", json=query, headers=bob))[-1][1], {"abstained": True})
            self.assertEqual(events(client.post("/v1/query", json={**query, "type": "pdf"}, headers=alice))[-1][1],
                             {"abstained": True})
            self.assertEqual(client.post("/v1/feedback", headers=alice,
                json={"request_id": answer[0][1]["request_id"], "rating": 1}).status_code, 204)
            self.assertEqual(client.post(f"/v1/documents/{doc['document_id']}/reindex", headers=alice).status_code, 202)
            self.assertEqual(await_job(client, doc["job_id"], alice)["state"], "ready")
            original = store.DATA / doc["document_id"]
            self.assertTrue(original.is_file())
            self.assertEqual(client.delete(f"/v1/documents/{doc['document_id']}", headers=alice).status_code, 204)
            self.assertFalse(original.exists())
            self.assertEqual(events(client.post("/v1/query", json=query, headers=alice))[-1][1], {"abstained": True})
            self.assertEqual(client.get("/ready").status_code, 200)

    def test_fixed_evaluation(self):
        fixture = json.loads(Path(__file__).with_name("evaluation.json").read_text(encoding="utf-8"))
        with TestClient(app) as client:
            account(client, "eval@example.test")
            user_id = client.get("/v1/me").json()["id"]
            job_ids = []
            for title, (date, content) in fixture["documents"].items():
                response = client.post("/v1/documents", data={"title": title, "note": content, "source_date": date})
                self.assertEqual(response.status_code, 202, response.text)
                job_ids.append(response.json()["job_id"])
            for job_id in job_ids:
                self.assertEqual(await_job(client, job_id)["state"], "ready")
            reference = datetime.fromisoformat(fixture["reference"])

            async def evaluate():
                hits = reciprocal = supported = abstentions = answerable = unanswerable = 0
                for question, title, fact, *prior in fixture["questions"]:
                    with patch("api.search.time_range", side_effect=lambda q, z: time_range(q, z, reference)):
                        sources, overview = await retrieve(user_id, question, "UTC", None, *prior)
                    if title:
                        answerable += 1
                        rank = next((index for index, source in enumerate(sources[:6], 1) if source["title"] == title), None)
                        if rank:
                            hits += 1
                            reciprocal += 1 / rank
                        answer = "".join([part async for part in generate(question, sources, overview)])
                        supported += any(source["title"] == title and
                                         any(fact.casefold() in line.casefold() and f"[{source['label']}]" in line
                                             for line in answer.splitlines()) for source in sources)
                    else:
                        unanswerable += 1
                        abstentions += not sources
                return hits/answerable, reciprocal/answerable, supported/answerable, abstentions/unanswerable

            recall, mrr, support, abstention = asyncio.run(evaluate())
            print(f"Evaluation: recall@6={recall:.3f}, MRR={mrr:.3f}, expected fact + citation={support:.3f}, abstention={abstention:.3f}")
            self.assertGreaterEqual(recall, .85)
            self.assertGreaterEqual(mrr, .70)
            self.assertGreaterEqual(support, .90)
            self.assertGreaterEqual(abstention, .90)


if __name__ == "__main__":
    unittest.main()
