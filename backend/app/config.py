from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Solar Lead OS - Feasibility Ops Agent"
    app_version: str = "0.3.0"
    environment: str = "local"

    use_mock_geocoding: bool = True
    use_mock_solar: bool = True

    google_geocoding_api_key: str | None = None
    google_solar_api_key: str | None = None
    google_maps_static_api_key: str | None = None
    google_places_api_key: str | None = None
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    featherless_api_key: str | None = None
    featherless_fallback_api_key: str | None = None
    featherless_base_url: str = "https://api.featherless.ai/v1"
    featherless_vision_model: str = "google/gemma-3-27b-it"
    featherless_manager_model: str = "google/gemma-3-27b-it"
    agent1_webhook_url: str | None = None
    agent1_test_mode_enabled: bool = True
    agent1_test_phone_number: str = "+4917662355154"
    voice_agent_name: str = "Alex"
    voice_agent_company: str = "SolarPingu"
    voice_agent_website: str = "solarpingu.com"
    voice_agent_opener: str = (
        "Hi, this is Alex from SolarPingu. I will be very brief. "
        "We help businesses check whether solar can lower their energy costs. "
        "Would you be open to looking at a quick estimate online?"
    )
    speechmatics_api_key: str | None = None
    speechmatics_fallback_api_key: str | None = None
    speechmatics_realtime_url: str = "wss://eu2.rt.speechmatics.com/v2/en"
    speechmatics_batch_url: str = "https://asr.api.speechmatics.com/v2/jobs/"
    speechmatics_sample_rate: int = 8000
    twilio_account_sid: str | None = None
    twilio_auth_token: str | None = None
    twilio_phone_number_sid: str | None = None
    twilio_from_number: str | None = None
    twilio_cold_account_sid: str | None = None
    twilio_cold_auth_token: str | None = None
    twilio_cold_phone_number_sid: str | None = None
    twilio_cold_from_number: str | None = None
    twilio_to_number: str | None = None
    twilio_public_base_url: str | None = None
    twilio_allow_real_manual_calls: bool = True
    twilio_record_calls: bool = False
    twilio_enable_media_stream: bool = False
    twilio_voice_language: str = "en-US"
    twilio_voice_name: str = "Polly.Joanna"
    telegram_bot_token: str | None = None
    telegram_bot_username: str = "agent1solarbot"
    telegram_control_bot_token: str | None = None
    telegram_control_bot_username: str = "solarcontrolbot"
    telegram_webhook_secret: str | None = None
    telegram_public_base_url: str | None = None
    call_recording_email_to: str | None = None
    call_recording_email_from: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_use_tls: bool = True

    electricity_price_per_kwh: float = Field(default=0.34, gt=0)
    feed_in_tariff_per_kwh: float = Field(default=0.08, ge=0)
    self_consumption_ratio: float = Field(default=0.55, ge=0, le=1)
    base_price_per_kwp_min: float = Field(default=1580, gt=0)
    base_price_per_kwp_max: float = Field(default=2040, gt=0)
    battery_addon_price_min: int = Field(default=2500, ge=0)
    battery_addon_price_max: int = Field(default=3000, ge=0)

    external_api_timeout_seconds: float = Field(default=8.0, gt=0)

    google_geocoding_url: str = "https://maps.googleapis.com/maps/api/geocode/json"
    google_solar_url: str = "https://solar.googleapis.com/v1/buildingInsights:findClosest"
    google_maps_static_url: str = "https://maps.googleapis.com/maps/api/staticmap"
    google_places_text_search_url: str = "https://places.googleapis.com/v1/places:searchText"
    gemini_api_base_url: str = "https://generativelanguage.googleapis.com"

    google_maps_static_zoom: int = Field(default=18, ge=0, le=21)
    google_maps_static_size: str = "640x360"
    google_maps_static_scale: int = Field(default=2, ge=1, le=4)
    google_maps_static_maptype: str = "roadmap"
    use_mock_places: bool = True
    finder_max_places_per_run: int = Field(default=6, ge=1, le=20)
    finder_candidate_concurrency: int = Field(default=3, ge=1, le=5)
    finder_candidate_timeout_seconds: float = Field(default=25.0, gt=0)
    agent1_webhook_max_attempts: int = Field(default=2, ge=1, le=5)

    model_config = SettingsConfigDict(
        env_file=("backend/.env", ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @property
    def geocoding_api_key(self) -> str | None:
        return self.google_geocoding_api_key or self.google_solar_api_key

    @property
    def maps_static_api_key(self) -> str | None:
        return (
            self.google_maps_static_api_key
            or self.google_geocoding_api_key
            or self.google_solar_api_key
        )

    @property
    def featherless_api_keys(self) -> list[str]:
        return _unique_nonempty([self.featherless_api_key, self.featherless_fallback_api_key])

    @property
    def speechmatics_api_keys(self) -> list[str]:
        return _unique_nonempty([self.speechmatics_api_key, self.speechmatics_fallback_api_key])


def _unique_nonempty(values: list[str | None]) -> list[str]:
    keys: list[str] = []
    seen: set[str] = set()
    for value in values:
        key = str(value or "").strip()
        if key and key not in seen:
            keys.append(key)
            seen.add(key)
    return keys


@lru_cache
def get_settings() -> Settings:
    return Settings()
