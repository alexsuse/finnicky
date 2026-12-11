"""add import tables and provenance

Revision ID: c9d4e7a1b2f3
Revises: b7e1c2d4f8a0
Create Date: 2026-12-11 15:32:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c9d4e7a1b2f3"
down_revision: Union[str, Sequence[str], None] = "b7e1c2d4f8a0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("cards") as batch_op:
        batch_op.add_column(sa.Column("printed_holder", sa.String(), nullable=True))

    with op.batch_alter_table("statements") as batch_op:
        batch_op.add_column(sa.Column("source", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("adjustment_explanation", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("card_subtotals_json", sa.String(), nullable=True))

    with op.batch_alter_table("transactions") as batch_op:
        batch_op.add_column(sa.Column("bank_category", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("original_currency", sa.String(length=3), nullable=True))
        batch_op.add_column(sa.Column("original_amount_text", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("original_amount_centavos", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("conversion_rate_text", sa.String(), nullable=True))

    op.create_table(
        "category_overrides",
        sa.Column("transaction_id", sa.String(), nullable=False),
        sa.Column("category_id", sa.String(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"]),
        sa.ForeignKeyConstraint(["transaction_id"], ["transactions.id"]),
        sa.PrimaryKeyConstraint("transaction_id"),
    )

    op.create_table(
        "import_runs",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("error_message", sa.String(), nullable=True),
        sa.CheckConstraint("status IN ('running', 'completed', 'failed', 'interrupted')"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "source_documents",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("run_id", sa.String(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("archive_key", sa.String(), nullable=False),
        sa.Column("original_filename", sa.String(), nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False),
        sa.Column("adapter_version", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("warnings_json", sa.String(), nullable=False),
        sa.Column("statement_id", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('accepted', 'needs_review', 'failed')"),
        sa.ForeignKeyConstraint(["run_id"], ["import_runs.id"]),
        sa.ForeignKeyConstraint(["statement_id"], ["statements.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("archive_key"),
        sa.UniqueConstraint("sha256"),
    )
    op.create_index("ix_source_documents_run_id", "source_documents", ["run_id"], unique=False)
    op.create_index("ix_source_documents_sha256", "source_documents", ["sha256"], unique=True)
    op.create_index(
        "ix_source_documents_statement_id", "source_documents", ["statement_id"], unique=False
    )

    op.create_table(
        "import_run_files",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("run_id", sa.String(), nullable=False),
        sa.Column("source_document_id", sa.String(), nullable=True),
        sa.Column("statement_id", sa.String(), nullable=True),
        sa.Column("filename", sa.String(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("warnings_json", sa.String(), nullable=False),
        sa.Column("message", sa.String(), nullable=True),
        sa.CheckConstraint("status IN ('accepted', 'needs_review', 'duplicate', 'failed')"),
        sa.ForeignKeyConstraint(["run_id"], ["import_runs.id"]),
        sa.ForeignKeyConstraint(["source_document_id"], ["source_documents.id"]),
        sa.ForeignKeyConstraint(["statement_id"], ["statements.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_import_run_files_run_id", "import_run_files", ["run_id"], unique=False)
    op.create_index(
        "ix_import_run_files_source_document_id",
        "import_run_files",
        ["source_document_id"],
        unique=False,
    )
    op.create_index(
        "ix_import_run_files_statement_id", "import_run_files", ["statement_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_import_run_files_statement_id", table_name="import_run_files")
    op.drop_index("ix_import_run_files_source_document_id", table_name="import_run_files")
    op.drop_index("ix_import_run_files_run_id", table_name="import_run_files")
    op.drop_table("import_run_files")

    op.drop_index("ix_source_documents_statement_id", table_name="source_documents")
    op.drop_index("ix_source_documents_sha256", table_name="source_documents")
    op.drop_index("ix_source_documents_run_id", table_name="source_documents")
    op.drop_table("source_documents")

    op.drop_table("import_runs")
    op.drop_table("category_overrides")

    with op.batch_alter_table("transactions") as batch_op:
        batch_op.drop_column("conversion_rate_text")
        batch_op.drop_column("original_amount_centavos")
        batch_op.drop_column("original_amount_text")
        batch_op.drop_column("original_currency")
        batch_op.drop_column("bank_category")

    with op.batch_alter_table("statements") as batch_op:
        batch_op.drop_column("card_subtotals_json")
        batch_op.drop_column("adjustment_explanation")
        batch_op.drop_column("source")

    with op.batch_alter_table("cards") as batch_op:
        batch_op.drop_column("printed_holder")
