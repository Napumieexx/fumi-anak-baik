import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _channel_ids() -> set[int]:
    raw = os.getenv("AI_ALLOWED_CHANNEL_IDS", "").strip()
    if not raw:
        return set()
    result = set()
    for item in raw.split(","):
        item = item.strip()
        if item.isdigit():
            result.add(int(item))
    return result


@dataclass(frozen=True)
class AISettings:
    gemini_api_key: str
    gemini_model: str
    openrouter_api_key: str
    openrouter_model: str
    tavily_api_key: str
    max_history_messages: int
    max_output_tokens: int
    temperature: float
    allowed_channel_ids: set[int]
    system_prompt: str


def load_settings() -> AISettings:
    return AISettings(
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
        openrouter_api_key=os.getenv("OPENROUTER_API_KEY", "").strip(),
        openrouter_model=os.getenv("OPENROUTER_MODEL", "openrouter/free").strip(),
        tavily_api_key=os.getenv("TAVILY_API_KEY", "").strip(),
        max_history_messages=max(2, min(_int_env("AI_MAX_HISTORY_MESSAGES", 12), 30)),
        max_output_tokens=max(200, min(_int_env("AI_MAX_OUTPUT_TOKENS", 1200), 4000)),
        temperature=max(0.0, min(_float_env("AI_TEMPERATURE", 0.7), 2.0)),
        allowed_channel_ids=_channel_ids(),
        system_prompt=os.getenv(
            "AI_SYSTEM_PROMPT",
            "Kamu adalah Fumi, asisten AI di server Discord. Jawab dalam bahasa yang digunakan pengguna, "
            "jelas, sopan, dan akurat. Jika tidak yakin, katakan bahwa kamu tidak yakin. "
            "Jangan mengarang sumber, fakta, atau kemampuan yang tidak kamu miliki. "
            "Untuk topik berisiko, berikan informasi yang aman dan sesuai usia."
        ).strip(),
    )
