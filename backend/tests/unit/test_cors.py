"""Unit tests for CORS configuration in FastAPI and SAM templates."""
from pathlib import Path
import yaml
from fastapi.testclient import TestClient

from src.config.aws import get_settings
from src.main import create_app


def _build_prod_client(monkeypatch, frontend_url: str = "https://resume-ranker-virid.vercel.app") -> TestClient:
    monkeypatch.setenv("ENVIRONMENT", "prod")
    monkeypatch.setenv("FRONTEND_URL", frontend_url)
    get_settings.cache_clear()
    app = create_app()
    return TestClient(app)


def test_cors_allows_configured_prod_origin_without_credentials(monkeypatch):
    client = _build_prod_client(monkeypatch)
    origin = "https://resume-ranker-virid.vercel.app"

    preflight = client.options(
        "/health",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "Content-Type,X-Session-ID",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers.get("access-control-allow-origin") == origin
    assert preflight.headers.get("access-control-allow-origin") != "*"
    assert preflight.headers.get("access-control-allow-credentials") is None

    res = client.get("/health", headers={"Origin": origin})
    assert res.headers.get("access-control-allow-origin") == origin
    assert res.headers.get("access-control-allow-credentials") is None


def test_cors_rejects_localhost_and_unlisted_origins_in_prod(monkeypatch):
    client = _build_prod_client(monkeypatch)

    for bad_origin in ("http://localhost:5173", "http://127.0.0.1:5173", "https://evil.example.com"):
        preflight = client.options(
            "/health",
            headers={
                "Origin": bad_origin,
                "Access-Control-Request-Method": "GET",
            },
        )
        assert preflight.headers.get("access-control-allow-origin") is None


def test_cors_allows_only_frontend_used_methods(monkeypatch):
    client = _build_prod_client(monkeypatch)
    origin = "https://resume-ranker-virid.vercel.app"

    for method in ("GET", "POST", "PATCH", "OPTIONS"):
        preflight = client.options(
            "/health",
            headers={"Origin": origin, "Access-Control-Request-Method": method},
        )
        assert preflight.status_code == 200

    disallowed = client.options(
        "/health",
        headers={"Origin": origin, "Access-Control-Request-Method": "DELETE"},
    )
    assert disallowed.status_code == 400


def test_prod_sam_templates_cors_config():
    repo_root = Path(__file__).resolve().parents[3]
    for rel_path in ("backend/deploy/template.yaml", "infra/template.yaml"):
        # Ignore CloudFormation intrinsic tags (!Ref, !Sub, !GetAtt, !Join)
        class _CfnLoader(yaml.SafeLoader):
            pass

        for tag in ("!Ref", "!Sub", "!GetAtt", "!Join", "!If", "!Equals", "!Not"):
            _CfnLoader.add_constructor(tag, lambda loader, node: None)

        data = yaml.load((repo_root / rel_path).read_text(), Loader=_CfnLoader)
        frontend_default = data["Parameters"]["FrontendOrigins"]["Default"]
        assert "localhost" not in frontend_default
        assert "127.0.0.1" not in frontend_default
        assert "*" not in frontend_default

        cors = data["Resources"]["ResumeRankingHttpApi"]["Properties"]["CorsConfiguration"]
        assert cors["AllowCredentials"] is False
        assert set(cors["AllowMethods"]) == {"GET", "POST", "PATCH", "OPTIONS"}
