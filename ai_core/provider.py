import asyncio
import aiohttp

from .settings import AISettings


class AIProviderError(RuntimeError):
    pass


class ProviderManager:
    """
    Primary: Gemini Developer API.
    Fallback: OpenRouter (OpenAI-compatible API), only when Gemini is temporarily unavailable.
    """

    GEMINI_TEMPORARY_STATUSES = {408, 429, 500, 502, 503, 504}

    def __init__(self, settings: AISettings, session: aiohttp.ClientSession):
        self.settings = settings
        self.session = session

    @staticmethod
    def _history_to_messages(history: list[dict], system_prompt: str, question: str) -> list[dict]:
        messages = [{"role": "system", "content": system_prompt}]
        for item in history:
            role = item.get("role")
            content = item.get("content", "")
            if role in ("user", "assistant") and isinstance(content, str) and content.strip():
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": question})
        return messages

    async def generate(self, history: list[dict], question: str) -> tuple[str, str]:
        # Try Gemini first when configured.
        if self.settings.gemini_api_key and self.settings.gemini_model:
            try:
                return await self._generate_gemini(history, question)
            except AIProviderError as exc:
                if not getattr(exc, "temporary", False):
                    raise
                print(f"[Fumi AI] Gemini sementara tidak tersedia: {exc}. Mencoba fallback.")

        # Use OpenRouter only if configured.
        if self.settings.openrouter_api_key:
            return await self._generate_openrouter(history, question)

        if not self.settings.gemini_api_key:
            raise AIProviderError(
                "GEMINI_API_KEY belum diisi. Isi juga OPENROUTER_API_KEY agar tersedia provider cadangan."
            )

        raise AIProviderError(
            "Gemini sedang tidak tersedia dan OPENROUTER_API_KEY belum diisi. "
            "Tambahkan API key provider cadangan atau coba lagi nanti."
        )

    async def _generate_gemini(self, history: list[dict], question: str) -> tuple[str, str]:
        api_key = self.settings.gemini_api_key
        model = self.settings.gemini_model

        contents = []
        for item in history:
            role = item.get("role")
            content = item.get("content", "")
            if role not in ("user", "assistant") or not isinstance(content, str):
                continue
            contents.append({
                "role": "user" if role == "user" else "model",
                "parts": [{"text": content}]
            })
        contents.append({"role": "user", "parts": [{"text": question}]})

        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent"
        )
        headers = {
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        }
        payload = {
            "systemInstruction": {"parts": [{"text": self.settings.system_prompt}]},
            "contents": contents,
            "generationConfig": {
                "temperature": self.settings.temperature,
                "maxOutputTokens": self.settings.max_output_tokens,
            },
        }

        try:
            async with self.session.post(url, headers=headers, json=payload) as response:
                body = await response.text()
                if response.status >= 400:
                    error = AIProviderError(f"Gemini API HTTP {response.status}: {body[:500]}")
                    error.temporary = response.status in self.GEMINI_TEMPORARY_STATUSES
                    raise error

                try:
                    data = await response.json(content_type=None)
                    parts = data["candidates"][0]["content"]["parts"]
                    answer = "\\n".join(
                        part.get("text", "")
                        for part in parts
                        if isinstance(part, dict) and isinstance(part.get("text"), str)
                    ).strip()
                except (ValueError, KeyError, IndexError, TypeError) as exc:
                    raise AIProviderError(
                        "Gemini mengembalikan respons kosong atau format yang tidak dikenali."
                    ) from exc

                if not answer:
                    feedback = data.get("promptFeedback", {}).get("blockReason")
                    if feedback:
                        raise AIProviderError(
                            f"Permintaan tidak dapat diproses oleh filter keamanan Gemini ({feedback})."
                        )
                    raise AIProviderError("Gemini mengembalikan jawaban kosong.")
                return answer, "Gemini"
        except AIProviderError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            error = AIProviderError(f"Koneksi ke Gemini gagal: {type(exc).__name__}")
            error.temporary = True
            raise error from exc

    async def _generate_openrouter(self, history: list[dict], question: str) -> tuple[str, str]:
        model = self.settings.openrouter_model or "openrouter/free"
        url = "https://openrouter.ai/api/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.openrouter_api_key}",
            "Content-Type": "application/json",
            "X-Title": "Fumi Discord Bot",
        }
        payload = {
            "model": model,
            "messages": self._history_to_messages(
                history, self.settings.system_prompt, question
            ),
            "temperature": self.settings.temperature,
            "max_tokens": self.settings.max_output_tokens,
        }

        try:
            async with self.session.post(url, headers=headers, json=payload) as response:
                body = await response.text()
                if response.status >= 400:
                    raise AIProviderError(
                        f"Provider cadangan HTTP {response.status}: {body[:500]}"
                    )
                try:
                    data = await response.json(content_type=None)
                    answer = data["choices"][0]["message"]["content"]
                except (ValueError, KeyError, IndexError, TypeError) as exc:
                    raise AIProviderError(
                        "Provider cadangan mengembalikan format respons yang tidak dikenali."
                    ) from exc

                if not isinstance(answer, str) or not answer.strip():
                    raise AIProviderError("Provider cadangan mengembalikan jawaban kosong.")
                return answer.strip(), f"OpenRouter ({model})"
        except AIProviderError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            raise AIProviderError(
                f"Koneksi ke provider cadangan gagal: {type(exc).__name__}"
            ) from exc
