import pytest


@pytest.mark.parametrize("module", ["app", "main"])
def test_routes(module):
    schema = __import__(module).app.openapi()
    paths = schema["paths"]
    for path in ["/health", "/api/metrics"]:
        assert "get" in paths[path]
    if module == "app":
        assert "get" in paths["/"]
        assert (
            "multipart/form-data"
            in paths["/api/upload"]["post"]["requestBody"]["content"]
        )
        assert "post" in paths["/api/chat"]
        assert schema["components"]["schemas"]["ChatRequest"]["required"] == [
            "question"
        ]
