"""Create the table for sessions: who stays signed in, and until when"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE sessions (
            -- Never the token itself, only its SHA-256 hash (always 32 bytes):
            -- whoever reads this table can't sign in with it
            token_hash bytea PRIMARY KEY CHECK (octet_length(token_hash) = 32),
            user_id    text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            expires_at timestamptz NOT NULL
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE sessions")
