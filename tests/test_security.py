from app.config import settings


def test_open_when_no_key_configured(client, monkeypatch):
    monkeypatch.setattr(settings, "app_api_key", "")
    assert client.get("/clients").status_code == 200


def test_key_required_when_configured(client, monkeypatch):
    monkeypatch.setattr(settings, "app_api_key", "s3cret")
    assert client.get("/clients").status_code == 401
    assert client.get("/clients", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/clients", headers={"X-API-Key": "s3cret"}).status_code == 200
    assert client.get("/clients", headers={"X-API-Key": "sécret".encode("latin-1")}).status_code == 401  # non-ASCII is safe
    assert client.get("/health").status_code == 200  # health stays public


def test_database_url_normalisation():
    from app.db import normalize_url

    assert normalize_url("postgres://u:p@h:5432/d") == "postgresql+psycopg://u:p@h:5432/d"
    assert normalize_url("postgresql://u:p@h/d") == "postgresql+psycopg://u:p@h/d"
    assert normalize_url("sqlite:///./x.db") == "sqlite:///./x.db"
