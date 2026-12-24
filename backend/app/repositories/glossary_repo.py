"""Repository for business_glossary table operations."""

from sqlalchemy import text

from backend.app.core.db import ro_engine, rw_engine


def list_glossary_rows() -> list[tuple]:
    with ro_engine.connect() as conn:
        return conn.execute(
            text(
                "SELECT glossary_id, term, definition, sql_formula, updated_by, updated_at "
                "FROM business_glossary ORDER BY glossary_id"
            )
        ).fetchall()


def upsert_glossary_term(term: str, definition: str, sql_formula: str, updated_by: str) -> None:
    with rw_engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO business_glossary (term, definition, sql_formula, updated_by)
                VALUES (:term, :definition, :sql_formula, :updated_by)
                ON CONFLICT (term) DO UPDATE SET
                    definition = EXCLUDED.definition,
                    sql_formula = EXCLUDED.sql_formula,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = NOW()
                """
            ),
            {
                "term": term,
                "definition": definition,
                "sql_formula": sql_formula,
                "updated_by": updated_by,
            },
        )
