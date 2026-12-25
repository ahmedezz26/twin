"""Add indexes for the two questions the twin asks most"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The sidebar: this user's conversations, newest first
    op.execute("CREATE INDEX conversations_by_user ON conversations (user_id, updated_at DESC)")
    # Opening a conversation: its messages in order. PostgreSQL doesn't index foreign keys by itself
    op.execute("CREATE INDEX messages_by_conversation ON messages (conversation_id, id)")


def downgrade() -> None:
    op.execute("DROP INDEX messages_by_conversation")
    op.execute("DROP INDEX conversations_by_user")
