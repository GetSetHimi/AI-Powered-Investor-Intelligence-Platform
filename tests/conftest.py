import secrets
import time

import jwt
import pytest
from fastapi.testclient import TestClient

from app import create_app
from config.runtime import Settings


@pytest.fixture
def cfg():
    return Settings(
        _env_file=None,
        environment="local",
        operator="analyst",
        organization="team",
        multi_tenant=False,
        jwt_secret=secrets.token_hex(32),
        database_url="postgresql+psycopg://invalid@127.0.0.1:1/test",
        enable_azure=False,
        model_dir=None,
        retrieval_mode="keyword",
        max_upload_bytes=1024,
    )


def issue(cfg, **override):
    now = int(time.time())
    claims = dict(
        sub=cfg.operator,
        org=cfg.organization,
        iat=now,
        exp=now + 60,
        iss="investor",
        aud="investor-api",
    )
    return jwt.encode(
        {**claims, **override}, cfg.jwt_secret.get_secret_value(), algorithm="HS256"
    )


@pytest.fixture
def client(cfg):
    with TestClient(create_app(cfg)) as c:
        c.headers.update({"Authorization": "Bearer " + issue(cfg)})
        yield c
