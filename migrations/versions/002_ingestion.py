"""Versioned sources, leased work, local index and immutable review snapshots."""

from alembic import op

revision = "002"
down_revision = "001"


def upgrade():
    op.execute("""CREATE TABLE filings(
        org text, document_id text, company text NOT NULL, fiscal_year int NOT NULL CHECK(fiscal_year BETWEEN 1000 AND 2999),
        kind text NOT NULL, period text NOT NULL, reference text NOT NULL,
        generation int NOT NULL DEFAULT 0, active text,
        PRIMARY KEY(org, document_id))""")
    op.execute("""CREATE TABLE sources(
        org text, digest text, data bytea, blob_key text,
        PRIMARY KEY(org,digest), CHECK(data IS NOT NULL OR blob_key IS NOT NULL))""")
    op.execute("""CREATE TABLE jobs(
        org text, id text, document_id text NOT NULL, digest text NOT NULL,
        pipeline text NOT NULL, actor text NOT NULL, base_generation int NOT NULL,
        state text NOT NULL DEFAULT 'queued' CHECK(state IN
        ('queued','running','retry','dead','cancelled','rejected','succeeded','conflict')),
        progress int NOT NULL DEFAULT 0 CHECK(progress BETWEEN 0 AND 100),
        attempts int NOT NULL DEFAULT 0, fence bigint NOT NULL DEFAULT 0,
        available timestamptz NOT NULL DEFAULT now(), lease timestamptz,
        created timestamptz NOT NULL DEFAULT now(), error_code text,
        observations jsonb, checks jsonb, review_revision int NOT NULL DEFAULT 0,
        PRIMARY KEY(org,id), UNIQUE(org,document_id,id),
        FOREIGN KEY(org,document_id) REFERENCES filings, FOREIGN KEY(org,digest) REFERENCES sources)""")
    op.execute(
        "ALTER TABLE filings ADD FOREIGN KEY(org,document_id,active) REFERENCES jobs(org,document_id,id)"
    )
    op.execute("CREATE INDEX ready_jobs ON jobs(org,state,available,lease)")
    op.execute("""CREATE TABLE job_events(
        seq bigserial PRIMARY KEY, org text NOT NULL, job text NOT NULL, actor text NOT NULL,
        event text NOT NULL, recorded timestamptz NOT NULL DEFAULT now(), FOREIGN KEY(org,job) REFERENCES jobs)""")
    op.execute("CREATE INDEX job_history ON job_events(org,job,seq)")
    op.execute("""CREATE TABLE operation_keys(
        org text, actor text, key text, payload text NOT NULL, result jsonb NOT NULL,
        PRIMARY KEY(org,actor,key))""")
    op.execute("""CREATE TABLE pages(
        org text, job text, page int, layout jsonb NOT NULL, PRIMARY KEY(org,job,page),
        FOREIGN KEY(org,job) REFERENCES jobs)""")
    op.execute("""CREATE TABLE embeddings(
        org text, model text, digest text, vector real[] NOT NULL CHECK(cardinality(vector)>0),
        PRIMARY KEY(org,model,digest))""")
    op.execute("""CREATE TABLE chunks(
        org text, job text, page int, ordinal int, parent text NOT NULL, heading text NOT NULL,
        content text NOT NULL, model text NOT NULL, digest text NOT NULL,
        PRIMARY KEY(org,job,page,ordinal), FOREIGN KEY(org,job,page) REFERENCES pages,
        FOREIGN KEY(org,model,digest) REFERENCES embeddings)""")
    op.execute("""CREATE TABLE reviews(
        org text, job text, revision int, actor text NOT NULL, reason text NOT NULL, decisions jsonb NOT NULL,
        recorded timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(org,job,revision),
        FOREIGN KEY(org,job) REFERENCES jobs)""")

    op.execute(
        "ALTER TABLE financial_metrics ADD COLUMN source_job text, ADD COLUMN source_revision int, ADD FOREIGN KEY(organization,source_job,source_revision) REFERENCES reviews"
    )


def downgrade():
    if op.get_bind().exec_driver_sql("SELECT EXISTS(SELECT FROM jobs)").scalar():
        raise RuntimeError("Restore a backup to preserve ingestion history")
    op.execute(
        "ALTER TABLE financial_metrics DROP COLUMN source_job, DROP COLUMN source_revision"
    )
    for table in (
        "reviews",
        "chunks",
        "embeddings",
        "pages",
        "operation_keys",
        "job_events",
        "jobs",
        "sources",
        "filings",
    ):
        op.execute(f"DROP TABLE {table} CASCADE")
