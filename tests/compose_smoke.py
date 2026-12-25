import os
import time
from uuid import uuid4

import httpx


def register(client):
    response = client.post("/v1/auth/register", json={
        "name": "Compose Smoke",
        "email": f"compose-{uuid4()}@example.test",
        "password": "compose-only-password-123",
    })
    response.raise_for_status()


if __name__ == "__main__":
    url = os.getenv("BRAIN_TEST_URL", "http://127.0.0.1:3000")
    with (
        httpx.Client(base_url=url, timeout=20, trust_env=False) as owner,
        httpx.Client(base_url=url, timeout=20, trust_env=False) as stranger,
    ):
        owner.get("/").raise_for_status()
        register(owner)
        register(stranger)
        response = owner.post("/v1/documents", files={
            "file": ("Observatory.md", b"# Telescope\nThe observatory winter program begins at 18:30.", "text/markdown"),
        })
        response.raise_for_status()
        doc = response.json()
        job = f"/v1/jobs/{doc['job_id']}"
        path = f"/v1/documents/{doc['document_id']}"
        assert stranger.get(job).status_code == 404
        assert stranger.delete(path).status_code == 404
        for _ in range(40):
            status = owner.get(job).raise_for_status().json()
            if status["state"] in ("ready", "failed"):
                break
            time.sleep(.5)
        assert status["state"] == "ready", status
        query = {"question": "When does the observatory winter program begin?", "timezone": "UTC"}
        answer = owner.post("/v1/query", json=query).raise_for_status().text
        assert "18:30" in answer and doc["document_id"] in answer and "event: done" in answer, answer
        assert '"abstained": true' in stranger.post("/v1/query", json=query).raise_for_status().text
        owner.delete(path).raise_for_status()
        assert '"abstained": true' in owner.post("/v1/query", json=query).raise_for_status().text
        print("Compose smoke passed: isolated accounts, object upload, worker indexing, hybrid retrieval, and deletion.")
