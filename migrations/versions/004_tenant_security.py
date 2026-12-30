"""Organization memberships and document-level read grants."""

import os

from alembic import op
from sqlalchemy import text

revision = "004"
down_revision = "003"


def upgrade():
    op.execute("""CREATE TABLE organizations(
        id text PRIMARY KEY CHECK(id ~ '^[a-zA-Z0-9_-]{1,64}$'),
        created timestamptz NOT NULL DEFAULT now()
    )""")
    op.execute(
        "INSERT INTO organizations(id) SELECT DISTINCT org FROM filings ON CONFLICT DO NOTHING"
    )
    configured_org = os.getenv("ORGANIZATION", "local")
    operator = os.getenv("OPERATOR", "analyst")
    op.get_bind().execute(
        text("INSERT INTO organizations(id) VALUES (:org) ON CONFLICT DO NOTHING"),
        {"org": configured_org},
    )
    op.execute("""CREATE TABLE memberships(
        org text NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
        actor text NOT NULL CHECK(length(actor) BETWEEN 1 AND 128),
        role text NOT NULL CHECK(role IN ('owner','admin','analyst','reviewer','reader')),
        active boolean NOT NULL DEFAULT true,
        created timestamptz NOT NULL DEFAULT now(),
        updated timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY(org,actor)
    )""")
    op.execute("""INSERT INTO memberships(org,actor,role)
        SELECT DISTINCT org,actor,'analyst' FROM jobs ON CONFLICT DO NOTHING""")
    op.get_bind().execute(
        text("""INSERT INTO memberships(org,actor,role) VALUES (:org,:actor,'owner')
            ON CONFLICT(org,actor) DO UPDATE SET role='owner',active=true"""),
        {"org": configured_org, "actor": operator},
    )
    op.execute(
        "ALTER TABLE filings ADD COLUMN restricted boolean NOT NULL DEFAULT false"
    )
    op.execute("""CREATE TABLE document_acl(
        org text NOT NULL,
        document_id text NOT NULL,
        actor text NOT NULL,
        permission text NOT NULL CHECK(permission='read'),
        granted_by text NOT NULL,
        created timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY(org,document_id,actor,permission),
        FOREIGN KEY(org,document_id) REFERENCES filings(org,document_id) ON DELETE CASCADE,
        FOREIGN KEY(org,actor) REFERENCES memberships(org,actor) ON DELETE CASCADE
    )""")
    op.execute("CREATE INDEX document_acl_actor ON document_acl(org,actor,document_id)")
    op.execute("""CREATE TABLE tenant_events(
        id bigserial PRIMARY KEY,
        org text NOT NULL REFERENCES organizations(id),
        actor text NOT NULL,
        action text NOT NULL,
        target text NOT NULL,
        details jsonb NOT NULL DEFAULT '{}',
        created timestamptz NOT NULL DEFAULT now()
    )""")
    op.execute(
        "CREATE INDEX tenant_events_recent ON tenant_events(org,created DESC,id DESC)"
    )


def downgrade():
    op.execute("DROP TABLE document_acl")
    op.execute("DROP TABLE tenant_events")
    op.execute("ALTER TABLE filings DROP COLUMN restricted")
    op.execute("DROP TABLE memberships")
    op.execute("DROP TABLE organizations")
