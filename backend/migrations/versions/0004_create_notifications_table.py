"""Create the table that counts the Telegram messages sent from each conversation"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE notifications (
            -- No foreign key: a message can be sent during the first answer, before the conversation is saved
            conversation_id uuid NOT NULL,
            kind            text NOT NULL CHECK (kind IN ('questions', 'contacts')),
            sent            integer NOT NULL CHECK (sent > 0),
            updated_at      timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (conversation_id, kind)
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE notifications")
