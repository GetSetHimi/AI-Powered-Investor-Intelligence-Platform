"""Create a private local configuration, refusing to overwrite existing settings."""

import os
import secrets
from pathlib import Path

if __name__ == "__main__":
    template = Path(".env.example").read_text()
    admin, app, signing, grafana = (secrets.token_hex(32) for _ in range(4))
    values = {
        "JWT_SECRET": signing,
        "POSTGRES_PASSWORD": admin,
        "APP_PASSWORD": app,
        "DATABASE_URL": f"postgresql+psycopg://investor_app:{app}@127.0.0.1:55432/investor",
        "MIGRATION_URL": f"postgresql+psycopg://postgres:{admin}@127.0.0.1:55432/investor",
        "GRAFANA_PASSWORD": grafana,
    }
    for key, value in values.items():
        template = template.replace(key + "=\n", key + "=" + value + "\n")
    with os.fdopen(
        os.open(".env", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
    ) as file:
        file.write(template)
