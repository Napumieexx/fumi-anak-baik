import aiohttp
import discord
from discord.ext import commands

from .provider import AIProviderError


class FumiWebSearch:
    """Tavily search adapter. Requires TAVILY_API_KEY."""

    ENDPOINT = "https://api.tavily.com/search"

    def __init__(self, api_key: str, session: aiohttp.ClientSession):
        self.api_key = api_key
        self.session = session

    async def search(self, query: str, *, topic: str = "general",
                     depth: str = "basic", max_results: int = 5,
                     include_images: bool = False) -> dict:
        if not self.api_key:
            raise AIProviderError(
                "Fitur pencarian belum dikonfigurasi. Isi TAVILY_API_KEY di Environment Variables."
            )
        payload = {
            "api_key": self.api_key,
            "query": query,
            "topic": topic,
            "search_depth": depth,
            "max_results": max(1, min(max_results, 10)),
            "include_answer": False,
            "include_raw_content": False,
            "include_images": include_images,
        }
        try:
            async with self.session.post(self.ENDPOINT, json=payload) as response:
                data = await response.json(content_type=None)
                if response.status >= 400:
                    # Do not echo request payload or credentials.
                    message = data.get("detail") or data.get("message") or "Permintaan pencarian ditolak."
                    raise AIProviderError(f"Layanan pencarian HTTP {response.status}: {str(message)[:300]}")
                return data
        except AIProviderError:
            raise
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise AIProviderError(f"Koneksi pencarian gagal: {type(exc).__name__}.") from exc


class FumiSearchCommands(commands.Cog):
    def __init__(self, bot, ai_cog):
        self.bot = bot
        self.ai = ai_cog
        self.searcher = FumiWebSearch(
            self.ai.settings.tavily_api_key,
            self.ai.session
        )

    async def _web_results(self, ctx, query: str, *, topic="general",
                           depth="basic", count=5, images=False):
        if ctx.guild is None:
            await ctx.reply("Command ini hanya tersedia di server.", mention_author=False)
            return None
        if not self.ai._channel_allowed(ctx.channel.id):
            await ctx.reply("Fumi AI tidak diaktifkan di channel ini.", mention_author=False)
            return None
        if not query.strip():
            await ctx.reply("Masukkan kata kunci pencarian.", mention_author=False)
            return None
        if not self.ai._check_cooldown(ctx.author.id):
            await ctx.reply("Tunggu 5 detik sebelum menggunakan AI lagi.", mention_author=False, delete_after=5)
            return None
        async with ctx.typing():
            return await self.searcher.search(
                query.strip(), topic=topic, depth=depth,
                max_results=count, include_images=images
            )

    @staticmethod
    def _format_results(data: dict, limit=5) -> str:
        rows = data.get("results") or []
        if not rows:
            return "Tidak ditemukan hasil yang cocok."
        lines = []
        for i, item in enumerate(rows[:limit], 1):
            title = discord.utils.escape_markdown(str(item.get("title") or "Tanpa judul"))[:180]
            url = str(item.get("url") or "")
            content = discord.utils.escape_markdown(str(item.get("content") or ""))[:420]
            date = item.get("published_date")
            date_text = f" · {date}" if date else ""
            lines.append(f"**{i}. [{title}]({url})**{date_text}\n{content}")
        return "\n\n".join(lines)

    async def _send_search(self, ctx, query, *, topic="general", depth="basic",
                           count=5, title="Hasil Pencarian", images=False):
        try:
            data = await self._web_results(
                ctx, query, topic=topic, depth=depth, count=count, images=images
            )
            if data is None:
                return
            embed = discord.Embed(
                title=title,
                description=self._format_results(data, count)[:4000],
                color=discord.Color.blurple()
            )
            embed.set_footer(text="Fumi AI • Web search · Periksa sumber asli untuk konteks lengkap")
            await ctx.reply(embed=embed, mention_author=False,
                            allowed_mentions=discord.AllowedMentions.none())
            if images:
                image_items = data.get("images") or []
                if image_items:
                    image_lines = []
                    for item in image_items[:5]:
                        if isinstance(item, str):
                            image_lines.append(item)
                        elif isinstance(item, dict):
                            image_lines.append(item.get("url") or item.get("image_url") or "")
                    image_lines = [u for u in image_lines if isinstance(u, str) and u.startswith("http")]
                    if image_lines:
                        await ctx.send("**Tautan gambar:**\n" + "\n".join(image_lines)[:1800])
        except AIProviderError as exc:
            await ctx.reply(f"⚠️ {str(exc)[:900]}", mention_author=False)
        except Exception as exc:
            print(f"[Fumi Search] {type(exc).__name__}: {exc}")
            await ctx.reply("⚠️ Pencarian gagal karena kesalahan internal.", mention_author=False)

    @commands.command(name="sc")
    async def search(self, ctx, *, query: str = ""):
        """Cari informasi di web. Contoh: !search berita teknologi terbaru"""
        await self._send_search(ctx, query, title="🔎 Fumi Web Search")

    @commands.command(name="image", aliases=["gambar"])
    async def image(self, ctx, *, query: str = ""):
        """Cari gambar di web. Contoh: !image aurora borealis"""
        await self._send_search(ctx, query, count=5, images=True, title="🖼️ Fumi Image Search")

    @commands.command(name="video", aliases=["vid"])
    async def video(self, ctx, *, query: str = ""):
        """Cari halaman video di web. Contoh: !video tutorial python"""
        await self._send_search(
            ctx, f"video {query}", count=7,
            title="🎬 Fumi Video Search"
        )

    @commands.command(name="news", aliases=["berita"])
    async def news(self, ctx, *, query: str = ""):
        """Cari berita terbaru. Contoh: !news berita Indonesia"""
        await self._send_search(
            ctx, query, topic="news", depth="advanced", count=7,
            title="📰 Fumi News Search"
        )

    async def _research_answer(self, ctx, query: str, *, mode: str, title: str):
        if ctx.guild is None:
            await ctx.reply("Command ini hanya tersedia di server.", mention_author=False)
            return
        if not self.ai._channel_allowed(ctx.channel.id):
            await ctx.reply("Fumi AI tidak diaktifkan di channel ini.", mention_author=False)
            return
        if not query.strip():
            await ctx.reply("Masukkan topik atau pertanyaan.", mention_author=False)
            return
        if not self.ai._check_cooldown(ctx.author.id):
            await ctx.reply("Tunggu 5 detik sebelum menggunakan AI lagi.", mention_author=False, delete_after=5)
            return
        try:
            async with ctx.typing():
                data = await self.searcher.search(
                    query, topic="news" if mode == "news" else "general",
                    depth="advanced", max_results=8
                )
                results = data.get("results") or []
                if not results:
                    await ctx.reply("Fumi tidak menemukan sumber yang cukup untuk menjawab.", mention_author=False)
                    return
                source_text = "\n\n".join(
                    f"[{i}] {r.get('title','')}\nURL: {r.get('url','')}\n"
                    f"Cuplikan: {str(r.get('content',''))[:1200]}"
                    for i, r in enumerate(results[:8], 1)
                )
                prompt = (
                    f"Kamu Fumi. Buat jawaban bahasa Indonesia untuk tugas: {mode}.\n"
                    f"Pertanyaan/topik: {query}\n\n"
                    "Gunakan hanya bukti dari cuplikan sumber di bawah. Bedakan fakta, "
                    "dugaan, dan hal yang belum terkonfirmasi. Jangan mengarang. "
                    "Jika sumber bertentangan atau bukti kurang, jelaskan keterbatasannya. "
                    "Sertakan daftar sumber dengan judul dan URL persis seperti diberikan. "
                    "Jangan menyatakan sudah memverifikasi isi halaman penuh; yang tersedia hanya hasil pencarian.\n\n"
                    f"SUMBER:\n{source_text}"
                )
                provider_mode = await self.ai.storage.get_provider_mode(ctx.guild.id)
                answer, provider_name = await self.ai.provider.generate(
                    [], prompt, provider_mode=provider_mode
                )
                embed = discord.Embed(
                    title=title,
                    description=answer[:3900],
                    color=discord.Color.blurple()
                )
                embed.set_footer(text=f"Fumi AI • {provider_name} + Web Search")
                await ctx.reply(embed=embed, mention_author=False,
                                allowed_mentions=discord.AllowedMentions.none())
        except AIProviderError as exc:
            await ctx.reply(f"⚠️ {str(exc)[:900]}", mention_author=False)
        except Exception as exc:
            print(f"[Fumi Research] {type(exc).__name__}: {exc}")
            await ctx.reply("⚠️ Riset gagal karena kesalahan internal.", mention_author=False)

    @commands.command(name="deepsearch", aliases=["deep"])
    async def deepsearch(self, ctx, *, query: str = ""):
        """Pencarian web mendalam dengan ringkasan berbasis sumber."""
        await self._research_answer(ctx, query, mode="deepsearch", title="🔬 Fumi Deep Search")

    @commands.command(name="research", aliases=["riset"])
    async def research(self, ctx, *, query: str = ""):
        """Susun laporan riset ringkas dengan sumber web."""
        await self._research_answer(ctx, query, mode="research", title="📚 Fumi Research")

    @commands.command(name="factcheck", aliases=["cekfakta"])
    async def factcheck(self, ctx, *, claim: str = ""):
        """Periksa klaim menggunakan hasil pencarian web."""
        await self._research_answer(ctx, claim, mode="fact-check", title="🧾 Fumi Fact Check")

    @commands.command(name="compare", aliases=["bandingkan"])
    async def compare(self, ctx, *, query: str = ""):
        """Bandingkan dua hal berdasarkan sumber web."""
        await self._research_answer(ctx, query, mode="comparison", title="⚖️ Fumi Compare")

    @commands.command(name="translate", aliases=["terjemah"])
    async def translate(self, ctx, *, text: str = ""):
        """Terjemahkan teks. Format: !translate en ke id | Hello"""
        if " | " not in text:
            await ctx.reply("Format: `!translate bahasa_asal ke bahasa_tujuan | teks`", mention_author=False)
            return
        instruction, source = text.split(" | ", 1)
        await self.ai._send_answer(ctx, f"Terjemahkan teks berikut sesuai instruksi {instruction}. Pertahankan makna dan format:\n{source}")

    @commands.command(name="summarize", aliases=["ringkas"])
    async def summarize(self, ctx, *, text: str = ""):
        """Ringkas teks. Format: !summarize <teks atau URL>"""
        await self.ai._send_answer(
            ctx,
            "Buat ringkasan yang akurat dan terstruktur dari materi berikut. "
            "Jangan menambahkan fakta yang tidak ada di materi:\n" + text
        )


async def setup(bot):
    ai_cog = bot.get_cog("FumiAICog")
    if ai_cog is None:
        raise RuntimeError("FumiAICog belum dimuat. Pastikan ai_core.cog dimuat lebih dahulu.")
    await bot.add_cog(FumiSearchCommands(bot, ai_cog))
