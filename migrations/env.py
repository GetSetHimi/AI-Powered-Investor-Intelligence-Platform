import os

from alembic import context
from dotenv import load_dotenv
from sqlalchemy import create_engine

from database.postgres_sql import database_url

load_dotenv()
engine = create_engine(
    database_url(os.environ["MIGRATION_URL"], os.getenv("ENVIRONMENT") == "local"),
    hide_parameters=True,
)
with engine.connect() as connection:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()
        if os.getenv("ENVIRONMENT") == "local" and os.getenv("LOCAL_APP_GRANTS") == "1":
            connection.exec_driver_sql(
                "GRANT SELECT, INSERT ON financial_metrics TO investor_app"
            )
            connection.exec_driver_sql(
                "GRANT USAGE ON SEQUENCE financial_metrics_id_seq TO investor_app"
            )
            version = connection.exec_driver_sql(
                "SELECT version_num FROM alembic_version"
            ).scalar()
            if version in ("002", "003", "004"):
                connection.exec_driver_sql(
                    "GRANT SELECT, INSERT, UPDATE ON filings,sources,jobs TO investor_app"
                )
                connection.exec_driver_sql(
                    "GRANT SELECT, INSERT ON reviews,job_events,pages,chunks,embeddings,operation_keys TO investor_app"
                )
                connection.exec_driver_sql(
                    "GRANT USAGE ON SEQUENCE job_events_seq_seq TO investor_app"
                )
            if version in ("003", "004"):
                connection.exec_driver_sql(
                    "GRANT SELECT, INSERT, UPDATE ON research_runs TO investor_app"
                )
            if version == "004":
                connection.exec_driver_sql(
                    "GRANT SELECT, INSERT ON organizations TO investor_app"
                )
                connection.exec_driver_sql(
                    "GRANT SELECT, INSERT, UPDATE, DELETE ON memberships,document_acl TO investor_app"
                )
                connection.exec_driver_sql(
                    "GRANT SELECT, INSERT ON tenant_events TO investor_app"
                )
                connection.exec_driver_sql(
                    "GRANT USAGE ON SEQUENCE tenant_events_id_seq TO investor_app"
                )
                connection.exec_driver_sql(
                    "GRANT UPDATE (restricted) ON filings TO investor_app"
                )
engine.dispose()
