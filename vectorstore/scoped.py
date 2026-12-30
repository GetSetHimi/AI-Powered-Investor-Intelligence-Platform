"""Azure supplies ranked IDs only. PostgreSQL supplies all returned evidence."""

from azure.search.documents.models import VectorizedQuery

from vectorstore.azure_ai_search import predicate


class AzureBackend:
    def __init__(self, store, chunks, organization=None):
        self.client = store.client
        organization = organization or store.organization
        self.positions = {c.key: i for i, c in enumerate(chunks)}
        versions = sorted({c.version for c in chunks})
        if not versions or any(len(v) != 64 or not v.isalnum() for v in versions):
            raise ValueError("Invalid authorized version list")
        self.filter = (
            predicate(organization)
            + " and search.in(version_id, '"
            + ",".join(versions)
            + "', ',')"
        )

    def fetch(self, limit, **kwargs):
        rows = self.client.search(
            filter=self.filter, select=["id"], top=limit, **kwargs
        )
        return [self.positions[row["id"]] for row in rows]

    def lexical(self, q, limit):
        return self.fetch(limit, search_text=q)

    def dense(self, vector, limit):
        return self.fetch(
            limit,
            search_text=None,
            vector_filter_mode="preFilter",
            vector_queries=[
                VectorizedQuery(
                    vector=vector, fields="content_vector", k_nearest_neighbors=limit
                )
            ],
        )


def sync_versions(client, org, chunks):
    for offset in range(0, len(chunks), 100):
        batch = chunks[offset : offset + 100]
        docs = [
            dict(
                id=c.key,
                organization=org,
                version_id=c.version,
                company=c.company,
                year=str(c.year),
                source_file=c.document,
                content=c.content,
                content_vector=c.vector,
            )
            for c in batch
        ]
        if any(not doc["content_vector"] for doc in docs):
            raise RuntimeError("Missing document vectors")
        results = client.upload_documents(docs)
        if {r.key for r in results if r.succeeded} != {c.key for c in batch}:
            raise RuntimeError("Incomplete Azure synchronization")
