"""Run locally with python -m scripts.token. Never log the output."""

import os
import time

import jwt

from config.runtime import Settings

if __name__ == "__main__":
    cfg = Settings()
    now = int(time.time())
    print(
        jwt.encode(
            dict(
                sub=os.getenv("TOKEN_ACTOR", cfg.operator),
                org=os.getenv("TOKEN_ORG", cfg.organization),
                iat=now,
                exp=now + 3600,
                iss="investor",
                aud="investor-api",
            ),
            cfg.jwt_secret.get_secret_value(),
            algorithm="HS256",
        )
    )
