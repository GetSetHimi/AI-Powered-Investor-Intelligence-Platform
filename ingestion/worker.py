"""Run one bounded consumer per process. Replicas share PostgreSQL leases."""

import asyncio
import json
import logging
import random
import signal

from dotenv import load_dotenv
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from config.runtime import WorkerSettings
from database.postgres_sql import make_engine
from ingestion.finance import candidates, checks
from ingestion.index import index
from ingestion.jobs import event, pipeline
from ingestion.layout import InvalidReport, parse, sections, transcribe
from ingestion.storage import SourceStore

log = logging.getLogger(__name__)


class LostLease(Exception):
    pass


def params(job):
    return dict(o=job["org"], j=job["id"], f=job["fence"])


GUARD = "org=:o AND id=:j AND fence=:f AND state='running' AND lease>clock_timestamp()"


class Worker:
    def __init__(self, sessions, cfg, client=None):
        self.sessions = sessions
        self.cfg = cfg
        self.storage = SourceStore(cfg)
        self.client = client

    async def claim(self):
        async with self.sessions.begin() as db:
            args = dict(
                p=pipeline(self.cfg),
                duration=self.cfg.lease_seconds,
                cap=self.cfg.max_attempts,
            )
            result = await db.execute(
                text("""WITH candidate AS (
              SELECT org,id FROM jobs WHERE pipeline=:p AND
              ((state IN ('queued','retry') AND available<=now()) OR (state='running' AND lease<=now()))
              ORDER BY available,created FOR UPDATE SKIP LOCKED LIMIT 1)
              UPDATE jobs j SET attempts=attempts+1,fence=fence+1,
              lease=now()+make_interval(secs=>:duration),progress=5,
              state=CASE WHEN attempts>=:cap THEN 'dead' ELSE 'running' END,
              error_code=CASE WHEN attempts>=:cap THEN 'lease_exhausted' ELSE NULL END
              FROM candidate c WHERE j.org=c.org AND j.id=c.id RETURNING j.*"""),
                args,
            )
            row = result.mappings().first()
            if not row:
                return None
            await event(db, row["org"], row["id"], "worker", row["state"])
            if row["state"] == "dead":
                return None
            return dict(row)

    async def pulse(self, job, progress=None):
        async with self.sessions.begin() as db:
            ok = await db.scalar(
                text(f"""UPDATE jobs SET lease=clock_timestamp()+make_interval(secs=>:secs),
                progress=coalesce(:progress,progress) WHERE {GUARD} RETURNING 1"""),
                {**params(job), "secs": self.cfg.lease_seconds, "progress": progress},
            )
            if not ok:
                raise LostLease()

    async def fail(self, job, invalid=False):
        state = (
            "rejected"
            if invalid
            else ("dead" if job["attempts"] >= self.cfg.max_attempts else "retry")
        )
        delay = min(900, 2 ** job["attempts"]) + random.random()
        async with self.sessions.begin() as db:
            ok = await db.scalar(
                text(f"""UPDATE jobs SET state=:s,error_code=:e,lease=NULL,
              available=now()+make_interval(secs=>:delay) WHERE {GUARD} RETURNING 1"""),
                {
                    **params(job),
                    "s": state,
                    "e": "invalid_report" if invalid else "processing_failed",
                    "delay": delay,
                },
            )
            if ok:
                await event(db, job["org"], job["id"], "worker", state)

    async def activate(self, job, pages, chunks, items):
        org, j = job["org"], job["id"]
        args = {**params(job), "d": job["document_id"]}
        async with self.sessions.begin() as db:
            generation = await db.scalar(
                text(
                    "SELECT generation FROM filings WHERE org=:o AND document_id=:d FOR UPDATE"
                ),
                args,
            )
            if not await db.scalar(
                text(f"SELECT 1 FROM jobs WHERE {GUARD} FOR UPDATE"), args
            ):
                raise LostLease()
            if generation != job["base_generation"]:
                await db.execute(
                    text(
                        "UPDATE jobs SET state='conflict',lease=NULL,error_code='version_conflict' WHERE org=:o AND id=:j"
                    ),
                    args,
                )
                await event(db, org, j, "worker", "conflict")
                return
            await db.execute(
                text("INSERT INTO pages VALUES (:o,:j,:n,CAST(:data AS jsonb))"),
                [dict(o=org, j=j, n=p["page"], data=json.dumps(p)) for p in pages],
            )
            await db.execute(
                text("""INSERT INTO chunks VALUES
                (:o,:j,:page,:ordinal,:parent,:heading,:content,:model,:digest)"""),
                [dict(o=org, j=j, **c) for c in chunks],
            )
            ok = await db.scalar(
                text(f"""UPDATE jobs SET state='succeeded',progress=100,lease=NULL,
                observations=CAST(:items AS jsonb),checks=CAST(:checks AS jsonb) WHERE {GUARD} RETURNING 1"""),
                {
                    **args,
                    "items": json.dumps([i.model_dump(mode="json") for i in items]),
                    "checks": json.dumps(checks(items)),
                },
            )
            if not ok:
                raise LostLease()
            await db.execute(
                text(
                    "UPDATE filings SET active=:j,generation=generation+1 WHERE org=:o AND document_id=:d"
                ),
                args,
            )
            await event(db, org, j, "worker", "succeeded")

    async def process(self, job):
        async def tick(n):
            await self.pulse(job, n)

        data = await self.storage.read(self.sessions, job)
        await tick(10)
        pages = await asyncio.to_thread(parse, data, self.cfg)
        await tick(35)
        await transcribe(pages, self.client, self.cfg)
        chunks = await asyncio.to_thread(sections, pages, job["id"])
        async with self.sessions() as db:
            year = await db.scalar(
                text("SELECT fiscal_year FROM filings WHERE org=:o AND document_id=:d"),
                dict(o=job["org"], d=job["document_id"]),
            )
        items = await asyncio.to_thread(lambda: list(candidates(pages, year)))
        await tick(50)
        await index(
            self.sessions,
            self.cfg,
            job["org"],
            self.client if self.cfg.enable_azure else None,
            chunks,
            tick,
        )
        await self.activate(job, pages, chunks, items)

    async def run_once(self):
        job = await self.claim()
        if not job:
            return False
        task = asyncio.create_task(self.process(job))
        try:
            while not task.done():
                done, _ = await asyncio.wait([task], timeout=self.cfg.lease_seconds / 3)
                if not done:
                    await self.pulse(job)
            await task
        except LostLease:
            log.info("Lease lost job=%s", job["id"])
        except InvalidReport:
            await self.fail(job, True)
        except Exception as exc:
            log.error("Job failed job=%s type=%s", job["id"], type(exc).__name__)
            await self.fail(job)
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        return True


async def main():
    load_dotenv()
    cfg = WorkerSettings()
    engine = make_engine(cfg)
    client = None
    if cfg.enable_azure or cfg.vision_deployment:
        from llm.azure_openai import get_openai_client

        client = get_openai_client(cfg.timeout_seconds)
    worker = Worker(async_sessionmaker(engine), cfg, client)
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    try:
        while not stop.is_set():
            if not await worker.run_once():
                await asyncio.sleep(1)
    finally:
        worker.storage.close()
        if client:
            client.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
