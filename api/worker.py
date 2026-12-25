import asyncio
import logging

from . import store
from .ingest import run_worker
from .telemetry import configure_tracing


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    configure_tracing("second-brain-worker")
    store.init()
    asyncio.run(run_worker())
