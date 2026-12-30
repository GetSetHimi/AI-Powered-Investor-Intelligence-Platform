import uuid
from types import SimpleNamespace

from azure.core.credentials import AzureKeyCredential
from azure.search.documents import SearchClient


def predicate(
    organization: str,
    company: str | None = None,
    year: int | None = None,
    source_file: str | None = None,
):
    if not organization:
        raise ValueError("Missing scope")
    fields = {
        "organization": organization,
        "company": company,
        "year": year,
        "source_file": source_file,
    }
    return " and ".join(
        f"{key} eq '{str(value).replace(chr(39), chr(39) * 2)}'"
        for key, value in fields.items()
        if value is not None
    )


class AzureAISearchVectorStore:
    def __init__(
        self,
        endpoint: str,
        api_key: str,
        index_name: str,
        organization: str,
        timeout: int,
    ):
        self.organization = organization
        self.client = SearchClient(
            endpoint=endpoint,
            index_name=index_name,
            credential=AzureKeyCredential(api_key),
            connection_timeout=timeout,
            read_timeout=timeout,
            retry_total=0,
        )

    def upload_chunks(self, chunks, embeddings, company, year, source_file):
        if not chunks:
            raise ValueError("No text")
        documents = [
            dict(
                id=str(uuid.uuid4()),
                organization=self.organization,
                company=company,
                year=str(year),
                source_file=source_file,
                content=chunk.page_content,
                content_vector=embeddings.embed_query(chunk.page_content),
            )
            for chunk in chunks
        ]
        results = self.client.upload_documents(documents)
        if len(results) != len(documents) or not all(
            item.succeeded for item in results
        ):
            raise RuntimeError("Incomplete index write")


class Retriever:
    def __init__(self, store: AzureAISearchVectorStore, source_file: str | None = None):
        self.store = store
        self.source_file = source_file

    def invoke(
        self,
        query: str,
        company: str | None = None,
        year: int | None = None,
        top_k: int = 20,
    ):
        scope = self.store.organization
        results = self.store.client.search(
            search_text=query,
            top=top_k,
            filter=predicate(scope, company, year, self.source_file),
        )
        documents = []
        for row in results:
            if row.get("organization") != scope or (
                self.source_file and row.get("source_file") != self.source_file
            ):
                raise RuntimeError("Search scope violation")
            documents.append(SimpleNamespace(page_content=row["content"]))
        return documents
