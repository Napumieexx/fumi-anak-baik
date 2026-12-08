import aiohttp
from .settings import AISettings


class AIProviderError(RuntimeError):
    pass


class ProviderManager:
    """Gemini primary with Groq automatic fallback; uses REST APIs only."""

    def __init__(self, settings: AISettings, session: aiohttp.ClientSession):
        self.settings = settings
        self.session = session

    async def generate(self, history: list[dict], question: str, *,
                       system_prompt: str | None = None,
                       provider_mode: str = "auto") -> tuple[str, str]:
        active_system_prompt = system_prompt if system_prompt is not None else self.settings.system_prompt
        mode = (provider_mode or "auto").lower().strip()
        if mode not in {"auto", "gemini", "groq", "deepseek"}:
            mode = "auto"

        order = ["gemini", "groq", "deepseek"]
        if mode != "auto":
            order = [mode] + [name for name in order if name != mode]

        errors: list[str] = []
        for name in order:
            api_key = getattr(self.settings, f"{name}_api_key", "")
            model = getattr(self.settings, f"{name}_model", "")
            if not api_key:
                errors.append(f"{name.title()}: API key belum diisi")
                continue
            try:
                if name == "gemini":
                    answer = await self._generate_gemini(history, question, active_system_prompt)
                    label = "Gemini"
                elif name == "groq":
                    answer = await self._generate_groq(history, question, active_system_prompt)
                    label = f"Groq ({model})"
                else:
                    answer = await self._generate_deepseek(history, question, active_system_prompt)
                    label = f"DeepSeek ({model})"
                return answer, label
            except AIProviderError as exc:
                errors.append(f"{name.title()}: {str(exc)}")

        raise AIProviderError("Semua provider yang tersedia gagal atau belum dikonfigurasi. " + " | ".join(errors)[:800])

    async def _generate_gemini(self, history: list[dict], question: str, system_prompt: str) -> str:
        model = self.settings.gemini_model
        if not model:
            raise AIProviderError("GEMINI_MODEL belum diisi")

        contents = []
        for item in history:
            role = item.get("role")
            content = item.get("content", "")
            if role not in ("user", "assistant") or not isinstance(content, str):
                continue
            contents.append({
                "role": "user" if role == "user" else "model",
                "parts": [{"text": content}],
            })
        contents.append({"role": "user", "parts": [{"text": question}]})

        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent"
        )
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {
                "temperature": self.settings.temperature,
                "maxOutputTokens": self.settings.max_output_tokens,
            },
        }
        try:
            async with self.session.post(
                url,
                headers={"x-goog-api-key": self.settings.gemini_api_key},
                json=payload,
            ) as response:
                if response.status >= 400:
                    # Do not retry here: quota errors should immediately fall back.
                    raise AIProviderError(f"Gemini HTTP {response.status}")
                data = await response.json(content_type=None)
                parts = data["candidates"][0]["content"]["parts"]
                answer = "\n".join(
                    part.get("text", "") for part in parts
                    if isinstance(part, dict) and isinstance(part.get("text"), str)
                ).strip()
                if not answer:
                    feedback = data.get("promptFeedback", {}).get("blockReason")
                    if feedback:
                        raise AIProviderError(f"Gemini diblokir filter keamanan ({feedback})")
                    raise AIProviderError("Gemini mengembalikan jawaban kosong")
                return answer
        except AIProviderError:
            raise
        except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise AIProviderError(f"Gemini gagal ({type(exc).__name__})") from exc

    async def _generate_groq(self, history: list[dict], question: str, system_prompt: str) -> str:
        model = self.settings.groq_model
        if not model:
            raise AIProviderError("GROQ_MODEL belum diisi")

        messages = [{"role": "system", "content": system_prompt}]
        for item in history:
            role = item.get("role")
            content = item.get("content", "")
            if role in ("user", "assistant") and isinstance(content, str) and content.strip():
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": question})

        payload = {
            "model": model,
            "messages": messages,
            "temperature": self.settings.temperature,
            "max_completion_tokens": self.settings.max_output_tokens,
        }
        try:
            async with self.session.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.settings.groq_api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            ) as response:
                if response.status >= 400:
                    raise AIProviderError(f"Groq HTTP {response.status}")
                data = await response.json(content_type=None)
                answer = data["choices"][0]["message"]["content"]
                if not isinstance(answer, str) or not answer.strip():
                    raise AIProviderError("Groq mengembalikan jawaban kosong")
                return answer.strip()
        except AIProviderError:
            raise
        except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise AIProviderError(f"Groq gagal ({type(exc).__name__})") from exc

    async def _generate_deepseek(self, history: list[dict], question: str, system_prompt: str) -> str:
        model = self.settings.deepseek_model
        if not model:
            raise AIProviderError("DEEPSEEK_MODEL belum diisi")

        messages = [{"role": "system", "content": system_prompt}]
        for item in history:
            role = item.get("role")
            content = item.get("content", "")
            if role in ("user", "assistant") and isinstance(content, str) and content.strip():
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": question})

        payload = {
            "model": model,
            "messages": messages,
            "temperature": self.settings.temperature,
            "max_tokens": self.settings.max_output_tokens,
            "stream": False,
        }
        try:
            async with self.session.post(
                "https://api.deepseek.com/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.settings.deepseek_api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            ) as response:
                if response.status >= 400:
                    raise AIProviderError(f"DeepSeek HTTP {response.status}")
                data = await response.json(content_type=None)
                answer = data["choices"][0]["message"]["content"]
                if not isinstance(answer, str) or not answer.strip():
                    raise AIProviderError("DeepSeek mengembalikan jawaban kosong")
                return answer.strip()
        except AIProviderError:
            raise
        except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise AIProviderError(f"DeepSeek gagal ({type(exc).__name__})") from exc
