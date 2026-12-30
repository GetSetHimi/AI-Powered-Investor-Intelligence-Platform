"""Persist bounded financial research runs and approval state."""

from alembic import op

revision = "003"
down_revision = "002"


def upgrade():
    op.execute("""CREATE TABLE research_runs(
        org text NOT NULL,
        id text NOT NULL,
        actor text NOT NULL,
        objective text NOT NULL CHECK(length(objective) BETWEEN 1 AND 4000),
        status text NOT NULL CHECK(status IN ('queued','running','awaiting_approval','published','failed')),
        report jsonb,
        error_code text,
        created timestamptz NOT NULL DEFAULT now(),
        updated timestamptz NOT NULL DEFAULT now(),
        published_at timestamptz,
        PRIMARY KEY(org,id)
    )""")
    op.execute(
        "CREATE INDEX research_actor_recent ON research_runs(org,actor,created DESC)"
    )


def downgrade():
    op.execute("DROP TABLE research_runs")
