"""Adopt existing metrics without guessing ownership."""

from alembic import op

revision = "001"
down_revision = None


def upgrade():
    op.execute("""
    CREATE TABLE IF NOT EXISTS financial_metrics (
        id SERIAL PRIMARY KEY, company VARCHAR(100), year VARCHAR(10),
        revenue TEXT, net_income TEXT, operating_income TEXT, cash_flow TEXT,
        total_assets TEXT, total_liabilities TEXT, risk_factors TEXT, growth_drivers TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)
    op.execute("ALTER TABLE financial_metrics ADD COLUMN organization VARCHAR(64)")
    op.execute("""CREATE INDEX metrics_latest ON financial_metrics
        (organization,company,year,created_at DESC NULLS LAST,id DESC)""")


def downgrade():
    # Never erase tenant attribution or expose scoped records to an old reader.
    op.execute("LOCK TABLE financial_metrics IN ACCESS EXCLUSIVE MODE")
    if (
        op.get_bind()
        .exec_driver_sql(
            "SELECT EXISTS (SELECT FROM financial_metrics WHERE organization IS NOT NULL)"
        )
        .scalar()
    ):
        raise RuntimeError(
            "Restore a pre-migration backup instead of dropping ownership"
        )
    op.drop_index("metrics_latest", table_name="financial_metrics")
    op.drop_column("financial_metrics", "organization")
