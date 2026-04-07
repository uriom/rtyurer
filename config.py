import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


class ConfigError(ValueError):
    pass


@dataclass(slots=True)
class Config:
    BOT_TOKEN: str
    ADMIN_IDS: list[str]
    PARSER_INTERVAL: float


def _parse_admin_ids(raw_value: str) -> list[str]:
    if not raw_value:
        return []
    return [admin_id.strip() for admin_id in raw_value.split(",") if admin_id.strip()]


def _parse_parser_interval(raw_value: str) -> float:
    try:
        value = float(raw_value)
    except (TypeError, ValueError) as exc:
        raise ConfigError("PARSER_INTERVAL must be a number") from exc

    if value <= 0:
        raise ConfigError("PARSER_INTERVAL must be greater than 0")

    return value


def load_config() -> Config:
    bot_token = (os.getenv("BOT_TOKEN") or "").strip()
    if not bot_token:
        raise ConfigError("BOT_TOKEN is required")

    return Config(
        BOT_TOKEN=bot_token,
        ADMIN_IDS=_parse_admin_ids(os.getenv("ADMIN_IDS", "")),
        PARSER_INTERVAL=_parse_parser_interval(os.getenv("PARSER_INTERVAL", "60")),
    )
