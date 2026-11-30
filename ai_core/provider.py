import aiohttp
from .settings import AISettings

class AIProviderError(RuntimeError):
    pass

class ProviderManager:
    """Gemini Developer API client using the native generateContent REST endpoint."""

    def __init__(self, settings: AISettings, session: aiohttp.ClientSession):
        self.settings = settings
        self.session = session

    async def generate(self, history: list[dict], question: str) -> tuple[str, str]:
        api_key = self.settings.gemini_api_key
        model = self.settings.gemini_model

        if not api_key:
            raise AIProviderError(
                "GEMINI_API_KEY belum diisi pada Environment Variables FadeHost."
            )
        if not model:
            raise AIProviderError("GEMINI_MODEL belum diisi.")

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
        contents.append({
            "role": "user",
            "parts": [{"text": question}]
        })

        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent"
        )
        headers = {
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        }
        payload = {
            "systemInstruction": {
                "parts": [{"text": self.settings.system_prompt}]
            },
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
                    # Never include the API key in error output.
                    raise AIProviderError(
                        f"Gemini API HTTP {response.status}: {body[:700]}"
                    )
                try:
                    data = await response.json(content_type=None)
                    parts = data["candidates"][0]["content"]["parts"]
                    answer = "\n".join(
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
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise AIProviderError(f"Koneksi ke Gemini gagal: {exc}") from exc
