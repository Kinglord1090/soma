from app.config import Settings


def test_cors_origins_default():
    assert Settings().cors_origins == ["http://localhost:5173"]


def test_cors_origins_from_env(monkeypatch):
    monkeypatch.setenv("SOMA_CORS_ORIGINS", '["https://a.example","https://b.example"]')
    assert Settings().cors_origins == ["https://a.example", "https://b.example"]
