import os
from datetime import datetime, timezone
from pathlib import Path

import boto3
from redis import Redis
from sqlalchemy import (Column, DateTime, ForeignKey, Index, Integer, MetaData,
                        String, Table, Text, UniqueConstraint, create_engine, text)
from sqlalchemy.types import UserDefinedType

DATA = Path(os.getenv("DATA_DIR", "data")).resolve()
DATABASE_URL = os.getenv("DATABASE_URL") or f"sqlite:///{DATA / 'brain.sqlite3'}"
POSTGRES = DATABASE_URL.startswith("postgresql")
DATA.mkdir(parents=True, exist_ok=True)
engine = create_engine(DATABASE_URL, pool_pre_ping=True)
redis = Redis.from_url(os.environ["REDIS_URL"], socket_timeout=5) if os.getenv("REDIS_URL") else None
bucket = os.getenv("S3_BUCKET")
s3 = boto3.client("s3", endpoint_url=os.getenv("S3_ENDPOINT")) if bucket else None
metadata = MetaData()


class Vector(UserDefinedType):
    cache_ok = True

    def get_col_spec(self, **_):
        return "vector(768)"


def now():
    return datetime.now(timezone.utc)


users = Table("users", metadata,
    Column("id", String(36), primary_key=True),
    Column("email", String(254), nullable=False, unique=True),
    Column("name", String(100), nullable=False),
    Column("password", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, default=now))
documents = Table("documents", metadata,
    Column("id", String(36), primary_key=True),
    Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("type", String(12), nullable=False),
    Column("title", String(250), nullable=False),
    Column("storage_key", String(36), nullable=False),
    Column("content_hash", String(64), nullable=False),
    Column("url", Text),
    Column("source_date", DateTime(timezone=True)),
    Column("ingested_at", DateTime(timezone=True), nullable=False, default=now),
    Column("status", String(16), nullable=False),
    UniqueConstraint("user_id", "type", "content_hash"))
chunks = Table("chunks", metadata,
    Column("id", String(36), primary_key=True),
    Column("document_id", ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("position", Integer, nullable=False),
    Column("heading", Text),
    Column("page", Integer),
    Column("text", Text, nullable=False),
    Column("embedding", Vector() if POSTGRES else Text, nullable=False),
    Column("embed_model", String(100), nullable=False),
    UniqueConstraint("document_id", "position"))
jobs = Table("jobs", metadata,
    Column("id", String(36), primary_key=True),
    Column("document_id", ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, unique=True),
    Column("state", String(16), nullable=False),
    Column("attempts", Integer, nullable=False, default=0),
    Column("last_error", Text),
    Column("available_at", DateTime(timezone=True), nullable=False, default=now),
    Column("run_id", String(36)))
feedback = Table("feedback", metadata,
    Column("id", String(36), primary_key=True),
    Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("rating", Integer, nullable=False),
    Column("request_id", String(36), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, default=now),
    UniqueConstraint("user_id", "request_id"))

Index("ix_documents_owner_date", documents.c.user_id, documents.c.source_date)
Index("ix_jobs_schedule", jobs.c.state, jobs.c.available_at)


def init():
    if s3:
        s3.head_bucket(Bucket=bucket)
    with engine.begin() as db:
        if POSTGRES:
            db.execute(text("SELECT pg_advisory_xact_lock(7805210)"))
            db.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        metadata.create_all(db)
        if POSTGRES:
            db.execute(text("CREATE INDEX IF NOT EXISTS chunks_hnsw ON chunks USING hnsw (embedding vector_cosine_ops)"))
            db.execute(text("CREATE INDEX IF NOT EXISTS chunks_fts ON chunks USING gin (to_tsvector('english', heading || ' ' || text))"))


def write_object(key, content):
    if s3:
        s3.put_object(Bucket=bucket, Key=key, Body=content)
    else:
        (DATA / key).write_bytes(content)


def read_object(key):
    if s3:
        with s3.get_object(Bucket=bucket, Key=key)["Body"] as body:
            return body.read()
    return (DATA / key).read_bytes()


def delete_object(key):
    if s3:
        s3.delete_object(Bucket=bucket, Key=key)
    else:
        (DATA / key).unlink(missing_ok=True)


def wake(job_id):
    if redis:
        redis.lpush("second-brain:ingest", job_id)
        redis.ltrim("second-brain:ingest", 0, 9999)
