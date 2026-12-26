import os
from pathlib import Path
from typing import Mapping
from dotenv import dotenv_values, load_dotenv

DEFAULT_MODELS = [
    "bulbul:v4-flash",
    "bulbul:v4-pro",
]


class ConfigError(ValueError):
    pass


def parse_positive_int(name: str, raw: str | None, default: int) -> int:
    if raw is None or str(raw).strip() == "":
        return default
    text = str(raw).strip()
    try:
        val = int(text)
    except ValueError as exc:
        raise ConfigError(
            f"Invalid integer configuration for {name}={raw!r}: expected a positive integer."
        ) from exc
    if val <= 0:
        raise ConfigError(
            f"Invalid configuration for {name}={raw!r}: value must be greater than zero."
        )
    return val


def parse_tts_models(
    raw: str | None, allowed: list[str] | tuple[str, ...] = tuple(DEFAULT_MODELS)
) -> list[str]:
    if raw is None or not str(raw).strip():
        return list(allowed)
    items = [m.strip() for m in str(raw).split(",") if m.strip()]
    if not items:
        raise ConfigError("TTS_MODELS cannot be empty.")
    allowed_set = set(allowed)
    seen: set[str] = set()
    for m in items:
        if m not in allowed_set:
            raise ConfigError(
                f"Unsupported model {m!r} in TTS_MODELS. Allowed models: {', '.join(allowed)}."
            )
        if m in seen:
            raise ConfigError(f"Duplicate model {m!r} in TTS_MODELS.")
        seen.add(m)
    return items


def load_settings(
    root: Path,
    environ: Mapping[str, str] | None = None,
    *,
    apply_dotenv_to_process: bool = False,
) -> dict:
    env_file = root / ".env"
    if apply_dotenv_to_process and env_file.exists():
        load_dotenv(env_file, override=False)

    file_vals: dict[str, str] = {}
    if env_file.exists():
        for k, v in dotenv_values(env_file).items():
            if k and v is not None:
                file_vals[k] = v

    proc_env = os.environ if environ is None else environ

    def get_var(key: str, default: str | None = None) -> str | None:
        if key in proc_env:
            return proc_env[key]
        if key in file_vals:
            return file_vals[key]
        return default

    raw_db = (get_var("HISAB_DB_PATH") or "").strip()
    if raw_db:
        p = Path(raw_db)
        db_path = p if p.is_absolute() else (root / p)
    else:
        db_path = root / "hisab.db"

    daily_limit = parse_positive_int("DAILY_LIMIT", get_var("DAILY_LIMIT"), 15)
    per_ip_limit = parse_positive_int(
        "PER_IP_DAILY_LIMIT", get_var("PER_IP_DAILY_LIMIT"), daily_limit
    )
    global_limit = parse_positive_int("GLOBAL_DAILY_LIMIT", get_var("GLOBAL_DAILY_LIMIT"), 50)
    feedback_limit = parse_positive_int(
        "FEEDBACK_HOURLY_LIMIT", get_var("FEEDBACK_HOURLY_LIMIT"), 20
    )
    retry_per_scan_limit = parse_positive_int(
        "TRANSLATE_RETRY_PER_SCAN_LIMIT",
        get_var("TRANSLATE_RETRY_PER_SCAN_LIMIT"),
        3,
    )
    retry_hourly_ip_limit = parse_positive_int(
        "TRANSLATE_RETRY_HOURLY_IP_LIMIT",
        get_var("TRANSLATE_RETRY_HOURLY_IP_LIMIT"),
        15,
    )
    tts_models = parse_tts_models(get_var("TTS_MODELS"), DEFAULT_MODELS)

    return {
        "db_path": db_path,
        "sarvam_api_key": get_var("SARVAM_API_KEY", "") or "",
        "admin_token": get_var("ADMIN_TOKEN", "") or "",
        "tts_models": tts_models,
        "daily_limit": daily_limit,
        "per_ip_daily_limit": per_ip_limit,
        "global_daily_limit": global_limit,
        "feedback_hourly_limit": feedback_limit,
        "translate_retry_per_scan_limit": retry_per_scan_limit,
        "translate_retry_hourly_ip_limit": retry_hourly_ip_limit,
        "trust_proxy_headers": (get_var("TRUST_PROXY_HEADERS", "0") or "0").strip() == "1",
    }
