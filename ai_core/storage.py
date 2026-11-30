import os
import aiosqlite

class AIStorage:
    def __init__(self, path: str = "data/fumi_ai.sqlite3"):
        self.path = path

    async def setup(self):
        folder = os.path.dirname(self.path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        async with aiosqlite.connect(self.path) as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS ai_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    channel_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            await db.execute("""
                CREATE INDEX IF NOT EXISTS idx_ai_history_thread
                ON ai_history(guild_id, channel_id, user_id, id)
            """)
            await db.commit()

    async def get_history(self, guild_id: int, channel_id: int, user_id: int, limit: int):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                """SELECT role, content FROM ai_history
                   WHERE guild_id=? AND channel_id=? AND user_id=?
                   ORDER BY id DESC LIMIT ?""",
                (guild_id, channel_id, user_id, limit)
            )
            rows = await cursor.fetchall()
        return [{"role": role, "content": content} for role, content in reversed(rows)]

    async def add_exchange(self, guild_id: int, channel_id: int, user_id: int,
                           user_text: str, assistant_text: str, keep: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT INTO ai_history (guild_id, channel_id, user_id, role, content) VALUES (?, ?, ?, 'user', ?)",
                (guild_id, channel_id, user_id, user_text)
            )
            await db.execute(
                "INSERT INTO ai_history (guild_id, channel_id, user_id, role, content) VALUES (?, ?, ?, 'assistant', ?)",
                (guild_id, channel_id, user_id, assistant_text)
            )
            # Keep only the newest N messages for this user's thread in this channel.
            await db.execute(
                """DELETE FROM ai_history
                   WHERE guild_id=? AND channel_id=? AND user_id=?
                   AND id NOT IN (
                       SELECT id FROM ai_history
                       WHERE guild_id=? AND channel_id=? AND user_id=?
                       ORDER BY id DESC LIMIT ?
                   )""",
                (guild_id, channel_id, user_id, guild_id, channel_id, user_id, keep)
            )
            await db.commit()

    async def clear_history(self, guild_id: int, channel_id: int, user_id: int) -> int:
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "DELETE FROM ai_history WHERE guild_id=? AND channel_id=? AND user_id=?",
                (guild_id, channel_id, user_id)
            )
            await db.commit()
            return cursor.rowcount
