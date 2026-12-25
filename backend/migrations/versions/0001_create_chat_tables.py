"""Create the tables for chats and their messages"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE conversations (
            id         uuid PRIMARY KEY,
            user_id    text,                                -- empty: the visitor isn't signed in
            title      text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()   -- the sidebar shows the newest first
        )
    """)
    op.execute("""
        CREATE TABLE messages (
            id              integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            -- Deleting a conversation deletes its messages too
            conversation_id uuid NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
            role            text NOT NULL CHECK (role IN ('user', 'assistant')),
            content         text NOT NULL,
            created_at      timestamptz NOT NULL DEFAULT now()
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE messages")
    op.execute("DROP TABLE conversations")
