import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from azure.core.exceptions import ResourceExistsError

from ingestion.index import embed
from ingestion.layout import transcribe
from ingestion.storage import SourceStore


def test_blob_recovery(cfg):
    store = SourceStore(cfg)
    store.container = Mock()
    blob = store.container.get_blob_client.return_value
    blob.upload_blob.side_effect = ResourceExistsError("already present")
    blob.download_blob.return_value.readall.return_value = b"existing"
    assert store.archive("team/object", b"existing") == b"existing"
    blob.upload_blob.assert_called_once_with(b"existing", overwrite=False)


def test_batch_order():
    client = Mock()
    rows = [SimpleNamespace(index=i, embedding=[i]) for i in (1, 0)]
    client.embeddings.create.return_value.data = rows
    assert embed(client, "azure:test:v1", ["a", "b"]) == [[0], [1]]
    client.embeddings.create.assert_called_once_with(model="test", input=["a", "b"])
    with pytest.raises(RuntimeError):
        embed(client, "azure:test:v1", ["a", "b", "c"])


def test_vision_opt_in(cfg):
    cfg.vision_deployment = "layout"
    client = Mock()
    client.chat.completions.create.return_value.choices = [
        SimpleNamespace(message=SimpleNamespace(content="transcribed"))
    ]
    pages = [{"image": None, "text": "direct"}, {"image": "cG5n", "text": "raw"}]
    asyncio.run(transcribe(pages, client, cfg))
    assert pages == [
        {"text": "direct"},
        {"text": "transcribed", "original": "raw", "method": "vision"},
    ]
    client.chat.completions.create.assert_called_once()
