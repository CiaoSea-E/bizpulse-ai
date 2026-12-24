"""Repository for user account queries."""

from sqlalchemy import text

from backend.app.core.db import rw_engine


def get_user_by_email(email: str) -> tuple | None:
    with rw_engine.connect() as conn:
        return conn.execute(
            text(
                """
                SELECT email, full_name, password_hash, role
                FROM users
                WHERE LOWER(email) = :email
                """
            ),
            {"email": email.strip().lower()},
        ).fetchone()
