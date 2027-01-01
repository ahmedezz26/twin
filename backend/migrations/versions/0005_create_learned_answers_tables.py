"""Create the tables for what the twin learns on Telegram: the open questions, and the answers"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE open_questions (
            telegram_message_id bigint PRIMARY KEY,   -- a reply on Telegram names the message it answers
            question            text NOT NULL,
            asked_at            timestamptz NOT NULL DEFAULT now()
        )
    """)
    # One row per answer, also when a question is answered again: nothing is overwritten, and the newest one counts
    op.execute("""
        CREATE TABLE learned_answers (
            id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            question    text NOT NULL,
            answer      text NOT NULL,
            answered_at timestamptz NOT NULL DEFAULT now()
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE learned_answers")
    op.execute("DROP TABLE open_questions")
