import asyncio
import math
import re

from sqlalchemy import text

from ingestion.jobs import digest, model


def lexical(content):
    vector = [0.0] * 512
    for word in re.findall(r"\w+", content.casefold()):
        vector[int(digest(word.encode())[:8], 16) % 512] += 1
    norm = math.hypot(*vector) or 1
    return [v / norm for v in vector]


def embed(client, name, texts):
    if name.startswith("minilm:"):
        from rag.models import encoder

        return encoder(client, "dense").predict(texts)
    if client is None:
        return [lexical(content) for content in texts]
    rows = client.embeddings.create(model=name.split(":")[1], input=texts).data
    rows = sorted(rows, key=lambda row: row.index)
    if [row.index for row in rows] != list(range(len(texts))):
        raise RuntimeError("Missing embedding")
    return [row.embedding for row in rows]


async def index(sessions, cfg, org, client, chunks, tick):
    name = model(cfg)
    params = dict(o=org, m=name)
    unique = {}
    for chunk in chunks:
        sha = digest(chunk["content"].encode())
        chunk.update(model=name, digest=sha)
        unique[sha] = chunk["content"]
    keys = list(unique)
    dimensions = None
    for offset in range(0, len(keys), 32):
        batch = keys[offset : offset + 32]
        async with sessions() as db:
            existing = dict(
                (
                    await db.execute(
                        text("""SELECT digest,cardinality(vector) FROM embeddings
             WHERE org=:o AND model=:m AND digest=ANY(:keys)"""),
                        {**params, "keys": batch},
                    )
                ).all()
            )
        missing = [key for key in batch if key not in existing]
        sizes = set(existing.values())
        if missing:
            vectors = await asyncio.to_thread(
                embed, client or cfg.model_dir, name, [unique[k] for k in missing]
            )
            if len(vectors) != len(missing) or any(
                not v or not all(map(math.isfinite, v)) for v in vectors
            ):
                raise RuntimeError("Incomplete embeddings")
            sizes.update(map(len, vectors))
        if len(sizes) != 1 or (dimensions and dimensions not in sizes):
            raise RuntimeError("Embedding dimension changed")
        dimensions = sizes.pop()
        if missing:
            async with sessions.begin() as db:
                await db.execute(
                    text("""INSERT INTO embeddings(org,model,digest,vector) VALUES (:o,:m,:h,:v)
                 ON CONFLICT DO NOTHING"""),
                    [
                        {**params, "h": k, "v": v}
                        for k, v in zip(missing, vectors, strict=True)
                    ],
                )
        await tick(50 + int(40 * min(offset + 32, len(keys)) / len(keys)))
