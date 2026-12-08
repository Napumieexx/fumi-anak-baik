import os
import aiosqlite


class AIStorage:
    """Private per-user history plus shared, speaker-labelled channel context."""

    def __init__(self, path: str = "data/fumi_ai.sqlite3"):
        self.path = path

    async def setup(self):
        folder = os.path.dirname(self.path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        async with aiosqlite.connect(self.path) as db:
            # Keep the existing personal-history table and its data intact.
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
            # Shared context contains only messages that were actually sent to Fumi.
            # Each row permanently records the real Discord speaker ID and display name.
            await db.execute("""
                CREATE TABLE IF NOT EXISTS ai_shared_context (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    channel_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    display_name TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            await db.execute("""
                CREATE INDEX IF NOT EXISTS idx_ai_shared_context_channel
                ON ai_shared_context(guild_id, channel_id, id)
            """)
            # Provider preference is server-wide and survives bot restarts.
            await db.execute("""
                CREATE TABLE IF NOT EXISTS ai_server_settings (
                    guild_id INTEGER PRIMARY KEY,
                    provider_mode TEXT NOT NULL DEFAULT 'auto'
                        CHECK(provider_mode IN ('auto', 'gemini', 'groq', 'deepseek')),
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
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

    async def get_shared_context(self, guild_id: int, channel_id: int, limit: int = 8):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                """SELECT user_id, display_name, content FROM ai_shared_context
                   WHERE guild_id=? AND channel_id=?
                   ORDER BY id DESC LIMIT ?""",
                (guild_id, channel_id, max(1, min(limit, 20)))
            )
            rows = await cursor.fetchall()
        rows.reverse()
        return [
            {"user_id": int(user_id), "display_name": display_name, "content": content}
            for user_id, display_name, content in rows
        ]

    async def add_exchange(self, guild_id: int, channel_id: int, user_id: int,
                           display_name: str, user_text: str, assistant_text: str,
                           keep: int, shared_keep: int = 40):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT INTO ai_history (guild_id, channel_id, user_id, role, content) VALUES (?, ?, ?, 'user', ?)",
                (guild_id, channel_id, user_id, user_text)
            )
            await db.execute(
                "INSERT INTO ai_history (guild_id, channel_id, user_id, role, content) VALUES (?, ?, ?, 'assistant', ?)",
                (guild_id, channel_id, user_id, assistant_text)
            )
            await db.execute(
                """DELETE FROM ai_history
                   WHERE guild_id=? AND channel_id=? AND user_id=?
                   AND id NOT IN (
                       SELECT id FROM ai_history WHERE guild_id=? AND channel_id=? AND user_id=?
                       ORDER BY id DESC LIMIT ?
                   )""",
                (guild_id, channel_id, user_id, guild_id, channel_id, user_id, keep)
            )
            await db.execute(
                """INSERT INTO ai_shared_context
                   (guild_id, channel_id, user_id, display_name, content)
                   VALUES (?, ?, ?, ?, ?)""",
                (guild_id, channel_id, user_id, display_name[:100], user_text[:4000])
            )
            await db.execute(
                """DELETE FROM ai_shared_context
                   WHERE guild_id=? AND channel_id=? AND id NOT IN (
                       SELECT id FROM ai_shared_context
                       WHERE guild_id=? AND channel_id=? ORDER BY id DESC LIMIT ?
                   )""",
                (guild_id, channel_id, guild_id, channel_id, shared_keep)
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

    async def clear_server_memory(self, guild_id: int) -> tuple[int, int]:
        """Clear all personal histories and shared context for one server."""
        async with aiosqlite.connect(self.path) as db:
            personal = await db.execute(
                "DELETE FROM ai_history WHERE guild_id=?",
                (guild_id,)
            )
            shared = await db.execute(
                "DELETE FROM ai_shared_context WHERE guild_id=?",
                (guild_id,)
            )
            await db.commit()
            return personal.rowcount, shared.rowcount


    async def get_provider_mode(self, guild_id: int) -> str:
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT provider_mode FROM ai_server_settings WHERE guild_id=?",
                (guild_id,)
            )
            row = await cursor.fetchone()
        return row[0] if row else "auto"

    async def set_provider_mode(self, guild_id: int, mode: str) -> None:
        mode = mode.lower().strip()
        if mode not in {"auto", "gemini", "groq", "deepseek"}:
            raise ValueError("Provider mode tidak valid.")
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """INSERT INTO ai_server_settings (guild_id, provider_mode)
                   VALUES (?, ?)
                   ON CONFLICT(guild_id) DO UPDATE SET
                     provider_mode=excluded.provider_mode,
                     updated_at=CURRENT_TIMESTAMP""",
                (guild_id, mode)
            )
            await db.commit()
