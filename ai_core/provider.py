import aiohttp
from .settings import AISettings


class AIProviderError(RuntimeError):
    pass


class ProviderManager:
    """Gemini primary with Groq automatic fallback; uses REST APIs only."""

    def __init__(self, settings: AISettings, session: aiohttp.ClientSession):
        self.settings = settings
        self.session = session

    async def generate(self, history: list[dict], question: str, *, system_prompt: str | None = None) -> tuple[str, str]:
        active_system_prompt = system_prompt if system_prompt is not None else self.settings.system_prompt
        errors: list[str] = []

        if self.settings.gemini_api_key:
            try:
                answer = await self._generate_gemini(history, question, active_system_prompt)
                return answer, "Gemini"
            except AIProviderError as exc:
                errors.append(str(exc))
        else:
            errors.append("GEMINI_API_KEY belum diisi")

        if self.settings.groq_api_key:
            try:
                answer = await self._generate_groq(history, question, active_system_prompt)
                return answer, f"Groq ({self.settings.groq_model})"
            except AIProviderError as exc:
                errors.append(str(exc))
        else:
            errors.append("GROQ_API_KEY belum diisi")

        # Keep Discord output short and avoid exposing raw upstream JSON.
        summary = " | ".join(errors)
        raise AIProviderError(
            "Semua provider AI gagal. Gemini: " + summary[:650]
        )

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
