"""Create an organization and its initial owner with a migration credential."""

import argparse
import os
import re

import psycopg
from sqlalchemy.engine import make_url


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("organization")
    parser.add_argument("owner_actor")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", args.organization):
        raise SystemExit("Invalid organization identifier")
    if not re.fullmatch(r"[^\x00-\x1f]{1,128}", args.owner_actor):
        raise SystemExit("Invalid actor identifier")
    url = make_url(os.environ["MIGRATION_URL"]).set(drivername="postgresql")
    with psycopg.connect(url.render_as_string(hide_password=False)) as db:
        with db.cursor() as cursor:
            cursor.execute(
                "INSERT INTO organizations(id) VALUES (%s) ON CONFLICT DO NOTHING RETURNING id",
                (args.organization,),
            )
            if cursor.fetchone() is None:
                raise SystemExit("Organization already exists")
            cursor.execute(
                "INSERT INTO memberships(org,actor,role) VALUES (%s,%s,'owner')",
                (args.organization, args.owner_actor),
            )
            cursor.execute(
                "INSERT INTO tenant_events(org,actor,action,target) VALUES (%s,%s,'organization_created',%s)",
                (args.organization, args.owner_actor, args.organization),
            )
    print(f"Provisioned organization {args.organization}")


if __name__ == "__main__":
    main()
