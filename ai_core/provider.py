import aiohttp
from .settings import ProviderConfig, AISettings

class AIProviderError(RuntimeError):
    pass

class ProviderManager:
    def __init__(self, settings: AISettings, session: aiohttp.ClientSession):
        self.settings = settings
        self.session = session

    def _available(self, provider: ProviderConfig) -> bool:
        return bool(provider.api_key and provider.base_url and provider.model)

    async def _request(self, provider: ProviderConfig, messages: list[dict]) -> str:
        url = provider.base_url.rstrip("/") + "/chat/completions"
        headers = {
            "Authorization": f"Bearer {provider.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": provider.model,
            "messages": messages,
            "temperature": self.settings.temperature,
            "max_tokens": self.settings.max_output_tokens,
        }
        try:
            async with self.session.post(url, headers=headers, json=payload) as response:
                body = await response.text()
                if response.status >= 400:
                    # Avoid printing credentials or full request headers.
                    raise AIProviderError(
                        f"{provider.name} provider HTTP {response.status}: {body[:500]}"
                    )
                try:
                    data = await response.json(content_type=None)
                    content = data["choices"][0]["message"]["content"]
                except (ValueError, KeyError, IndexError, TypeError) as exc:
                    raise AIProviderError(
                        f"{provider.name} provider returned an unsupported response format."
                    ) from exc

                if isinstance(content, list):
                    content = "\n".join(
                        part.get("text", "") for part in content if isinstance(part, dict)
                    )
                if not isinstance(content, str) or not content.strip():
                    raise AIProviderError(f"{provider.name} provider returned an empty answer.")
                return content.strip()
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise AIProviderError(f"{provider.name} provider connection failed: {exc}") from exc

    async def generate(self, history: list[dict], question: str) -> tuple[str, str]:
        messages = [{"role": "system", "content": self.settings.system_prompt}]
        messages.extend(history)
        messages.append({"role": "user", "content": question})

        providers = [self.settings.primary, self.settings.fallback]
        errors = []
        for provider in providers:
            if not self._available(provider):
                continue
            try:
                answer = await self._request(provider, messages)
                return answer, provider.name
            except AIProviderError as exc:
                errors.append(str(exc))

        if not errors:
            raise AIProviderError(
                "Belum ada provider AI yang dikonfigurasi. Isi OPENAI_API_KEY dan OPENAI_MODEL, "
                "atau konfigurasi FALLBACK_API_KEY, FALLBACK_BASE_URL, dan FALLBACK_MODEL."
            )
        raise AIProviderError("Semua provider AI gagal. " + " | ".join(errors))
