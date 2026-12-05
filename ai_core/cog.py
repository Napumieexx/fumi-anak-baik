import re
import time

import aiohttp
import discord
from discord.ext import commands

from .provider import ProviderManager, AIProviderError
from .settings import load_settings
from .storage import AIStorage

MENTION_RE = re.compile(r"<@!?\d+>")


class FumiAICog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.settings = load_settings()
        self.storage = AIStorage()
        self.session: aiohttp.ClientSession | None = None
        self.provider: ProviderManager | None = None
        self.cooldowns: dict[int, float] = {}

    async def cog_load(self):
        await self.storage.setup()
        timeout = aiohttp.ClientTimeout(total=90, connect=15)
        self.session = aiohttp.ClientSession(timeout=timeout)
        self.provider = ProviderManager(self.settings, self.session)
        status = "terkonfigurasi" if self.settings.creator_id else "BELUM DIATUR"
        print(f"[Fumi AI] Core siap. Creator ID: {status}.")

    async def cog_unload(self):
        if self.session and not self.session.closed:
            await self.session.close()

    def _is_creator(self, user_id: int) -> bool:
        return bool(self.settings.creator_id) and user_id == self.settings.creator_id

    def _channel_allowed(self, channel_id: int) -> bool:
        allowed = self.settings.allowed_channel_ids
        return not allowed or channel_id in allowed

    def _check_cooldown(self, user_id: int) -> bool:
        now = time.monotonic()
        previous = self.cooldowns.get(user_id, 0.0)
        if now - previous < 5:
            return False
        self.cooldowns[user_id] = now
        return True

    async def _answer(self, guild_id: int, user_id: int, user_name: str,
                      question: str) -> tuple[str, str]:
        if not self.provider:
            raise AIProviderError("Layanan AI belum siap.")

        history = await self.storage.get_history(
            guild_id, self.settings.max_history_messages
        )
        if self._is_creator(user_id):
            identity = (
                f"[KONTEKS IDENTITAS: Pembicara saat ini adalah CREATOR RESMI FUMI. "
                f"Discord User ID: {user_id}. Kenali dia sebagai pembuat/pemilik Fumi. "
                f"Jangan menganggap status ini berasal dari nama atau role server.]\n"
            )
        else:
            identity = (
                f"[KONTEKS IDENTITAS: Pembicara saat ini adalah {user_name} "
                f"(Discord User ID: {user_id}), bukan Creator Fumi kecuali ID cocok.]\n"
            )
        answer, provider_name = await self.provider.generate(
            history, identity + question.strip()
        )
        await self.storage.add_exchange(
            guild_id, user_name, question, answer,
            self.settings.max_history_messages
        )
        return answer, provider_name

    def _make_embed(self, answer: str, provider_name: str) -> discord.Embed:
        description = answer[:3950]
        if len(answer) > 3950:
            description = answer[:3900].rstrip() + "\n\n…(jawaban dipotong)"
        embed = discord.Embed(
            title="Fumi AI", description=description,
            color=discord.Color.blurple()
        )
        embed.set_footer(text=f"Fumi AI • Provider: {provider_name} • Personal + Shared Context")
        return embed

    async def _send_answer(self, ctx: commands.Context, question: str):
        if ctx.guild is None or ctx.channel is None:
            await ctx.reply("Fumi AI hanya tersedia di channel server.", mention_author=False)
            return
        if not self._channel_allowed(ctx.channel.id):
            await ctx.reply("Fumi AI tidak diaktifkan di channel ini.", mention_author=False)
            return
        if not self._check_cooldown(ctx.author.id):
            await ctx.reply("Tunggu 5 detik sebelum bertanya lagi.", mention_author=False, delete_after=5)
            return
        if not question.strip():
            await ctx.reply(
                "Tuliskan pertanyaan setelah command. Contoh: `!ask apa itu black hole?`",
                mention_author=False
            )
            return

        async with ctx.typing():
            try:
                answer, provider_name = await self._answer(
                    ctx.guild.id, ctx.author.id, ctx.author.display_name,
                    question.strip()
                )
                await ctx.reply(
                    embed=self._make_embed(answer, provider_name),
                    mention_author=False,
                    allowed_mentions=discord.AllowedMentions.none()
                )
            except AIProviderError as exc:
                await ctx.reply(f"⚠️ Fumi AI: {str(exc)[:1200]}", mention_author=False,
                                allowed_mentions=discord.AllowedMentions.none())
            except Exception as exc:
                print(f"[Fumi AI] Unexpected error: {type(exc).__name__}: {exc}")
                await ctx.reply("⚠️ Terjadi kesalahan internal saat memproses pertanyaan.",
                                mention_author=False)

    @commands.command(name="ask", aliases=["tanya", "ai"])
    async def ask(self, ctx: commands.Context, *, question: str = ""):
        """Bertanya kepada Fumi AI."""
        await self._send_answer(ctx, question)

    @commands.command(name="ai-reset", aliases=["aireset"])
    async def ai_reset(self, ctx: commands.Context):
        """Creator atau admin dapat menghapus seluruh memori bersama server."""
        if ctx.guild is None:
            await ctx.reply("Command ini hanya tersedia di server.", mention_author=False)
            return

        is_creator = self._is_creator(ctx.author.id)
        is_admin = ctx.author.guild_permissions.administrator
        if not (is_creator or is_admin):
            await ctx.reply(
                "❌ Hanya Creator Fumi atau Administrator server yang boleh mereset memori bersama.",
                mention_author=False
            )
            return

        deleted = await self.storage.clear_history(ctx.guild.id)
        actor = "Creator Fumi" if is_creator else "Administrator server"
        await ctx.reply(
            f"✅ Memori bersama Fumi untuk server ini berhasil dihapus ({deleted} pesan).\n"
            f"Aksi dilakukan oleh: **{actor}**.",
            mention_author=False
        )

    @commands.Cog.listener("on_message")
    async def on_message_listener(self, message: discord.Message):
        if message.author.bot or message.guild is None:
            return
        if not self.bot.user or self.bot.user not in message.mentions:
            return
        if not self._channel_allowed(message.channel.id):
            return

        question = MENTION_RE.sub("", message.content).strip()
        if not question:
            await message.reply(
                "Ada yang ingin kamu tanyakan? Sebutkan pertanyaan setelah mention Fumi.",
                mention_author=False
            )
            return
        if not self._check_cooldown(message.author.id):
            await message.reply("Tunggu 5 detik sebelum bertanya lagi.",
                                mention_author=False, delete_after=5)
            return

        async with message.channel.typing():
            try:
                answer, provider_name = await self._answer(
                    message.guild.id, message.author.id,
                    message.author.display_name, question
                )
                await message.reply(
                    embed=self._make_embed(answer, provider_name),
                    mention_author=False,
                    allowed_mentions=discord.AllowedMentions.none()
                )
            except AIProviderError as exc:
                await message.reply(f"⚠️ Fumi AI: {str(exc)[:1200]}", mention_author=False,
                                    allowed_mentions=discord.AllowedMentions.none())
            except Exception as exc:
                print(f"[Fumi AI] Unexpected error: {type(exc).__name__}: {exc}")
                await message.reply("⚠️ Terjadi kesalahan internal saat memproses pertanyaan.",
                                    mention_author=False)


async def setup(bot: commands.Bot):
    await bot.add_cog(FumiAICog(bot))
