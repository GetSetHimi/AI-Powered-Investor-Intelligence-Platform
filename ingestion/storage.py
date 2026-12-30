"""Uploads are durable in PostgreSQL before any remote call."""

import asyncio

from sqlalchemy import text

from ingestion.jobs import digest


class SourceStore:
    def __init__(self, cfg):
        self.container = None
        if cfg.blob_connection:
            from azure.storage.blob import ContainerClient

            self.container = ContainerClient.from_connection_string(
                cfg.blob_connection.get_secret_value(),
                cfg.blob_container,
                retry_total=0,
                connection_timeout=cfg.timeout_seconds,
                read_timeout=cfg.timeout_seconds,
            )

    def archive(self, key, data):
        from azure.core.exceptions import ResourceExistsError

        if self.container is None:
            raise RuntimeError("No blob container")
        blob = self.container.get_blob_client(key)
        if data is not None:
            try:
                blob.upload_blob(data, overwrite=False)
            except ResourceExistsError:
                # A previous attempt may have uploaded before losing its lease.
                return blob.download_blob().readall()
        return blob.download_blob().readall()

    async def read(self, sessions, job):
        args = {"o": job["org"], "h": job["digest"]}
        async with sessions() as db:
            row = (
                await db.execute(
                    text(
                        "SELECT data,blob_key FROM sources WHERE org=:o AND digest=:h"
                    ),
                    args,
                )
            ).one()
        data = row.data
        if self.container:
            key = job["org"] + "/" + job["digest"] + ".pdf"
            data = await asyncio.to_thread(self.archive, key, data)
            if digest(data) == args["h"] and row.data is not None:
                async with sessions.begin() as db:
                    await db.execute(
                        text(
                            "UPDATE sources SET data=NULL,blob_key=:k WHERE org=:o AND digest=:h"
                        ),
                        {**args, "k": key},
                    )
        if data is None or digest(data) != args["h"]:
            raise RuntimeError("Source verification failed")
        return data

    def close(self):
        if self.container:
            self.container.close()
