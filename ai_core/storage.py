import os
import aiosqlite


class AIStorage:
    """Shared AI conversation memory, isolated by Discord server (guild)."""

    def __init__(self, path: str = "data/fumi_ai.sqlite3"):
        self.path = path

    async def setup(self):
        folder = os.path.dirname(self.path)
        if folder:
            os.makedirs(folder, exist_ok=True)

        async with aiosqlite.connect(self.path) as db:
            # Separate table: existing personal history is preserved and is NOT
            # silently exposed to the new shared server memory.
            await db.execute("""
                CREATE TABLE IF NOT EXISTS ai_shared_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            await db.execute("""
                CREATE INDEX IF NOT EXISTS idx_ai_shared_history_guild
                ON ai_shared_history(guild_id, id)
            """)
            await db.commit()

    async def get_history(self, guild_id: int, limit: int):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                """SELECT role, content FROM ai_shared_history
                   WHERE guild_id=?
                   ORDER BY id DESC LIMIT ?""",
                (guild_id, limit)
            )
            rows = await cursor.fetchall()

        return [
            {"role": role, "content": content}
            for role, content in reversed(rows)
        ]

    async def add_exchange(
        self,
        guild_id: int,
        user_name: str,
        user_text: str,
        assistant_text: str,
        keep: int,
    ):
        # Include the speaker's display name so Fumi can follow a group chat.
        labeled_user_text = f"{user_name}: {user_text}"

        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """INSERT INTO ai_shared_history (guild_id, role, content)
                   VALUES (?, 'user', ?)""",
                (guild_id, labeled_user_text)
            )
            await db.execute(
                """INSERT INTO ai_shared_history (guild_id, role, content)
                   VALUES (?, 'assistant', ?)""",
                (guild_id, assistant_text)
            )

            # Keep only the newest N messages for this server's shared memory.
            await db.execute(
                """DELETE FROM ai_shared_history
                   WHERE guild_id=?
                   AND id NOT IN (
                       SELECT id FROM ai_shared_history
                       WHERE guild_id=?
                       ORDER BY id DESC LIMIT ?
                   )""",
                (guild_id, guild_id, keep)
            )
            await db.commit()

    async def clear_history(self, guild_id: int) -> int:
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "DELETE FROM ai_shared_history WHERE guild_id=?",
                (guild_id,)
            )
            await db.commit()
            return cursor.rowcount
