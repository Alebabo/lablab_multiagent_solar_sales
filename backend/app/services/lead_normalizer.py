import hashlib
import re
from typing import Any

from app.models import NormalizedWebsiteLead, WebsiteLeadNormalizeRequest


NAME_KEYS = ("name", "full_name", "fullname", "contact", "kontakt", "company")
EMAIL_KEYS = ("email", "e_mail", "mail")
PHONE_KEYS = ("phone", "telefon", "tel", "mobile", "handy")
ADDRESS_KEYS = ("address", "adresse", "street", "strasse", "straße", "location")
INTEREST_KEYS = ("interest", "interesse", "product", "service", "topic")
MESSAGE_KEYS = ("message", "nachricht", "comment", "comments", "note", "notes")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE_RE = re.compile(r"(?:\+?\d[\d\s()./-]{6,}\d)")


class WebsiteLeadNormalizer:
    def normalize(self, request: WebsiteLeadNormalizeRequest) -> NormalizedWebsiteLead:
        flattened = _flatten(request.raw)
        used_keys: set[str] = set()
        name = _first_value(flattened, NAME_KEYS, used_keys)
        email = _first_value(flattened, EMAIL_KEYS, used_keys) or _first_regex(
            flattened,
            EMAIL_RE,
            used_keys,
        )
        phone = _first_value(flattened, PHONE_KEYS, used_keys) or _first_regex(
            flattened,
            PHONE_RE,
            used_keys,
        )
        address = _first_value(flattened, ADDRESS_KEYS, used_keys)
        interest = _first_value(flattened, INTEREST_KEYS, used_keys)
        message = _first_value(flattened, MESSAGE_KEYS, used_keys)
        unmapped = {key: value for key, value in flattened.items() if key not in used_keys}
        confidence = _confidence(name, email, phone, address, interest, message)
        lead_id = _lead_id(email=email, phone=phone, name=name, address=address)
        return NormalizedWebsiteLead(
            leadId=lead_id,
            name=name,
            email=email,
            phone=phone,
            address=address,
            interest=interest,
            message=message,
            sourceUrl=request.sourceUrl,
            confidence=confidence,
            unmappedFields=unmapped,
        )


def _flatten(raw: dict[str, Any], prefix: str = "") -> dict[str, str]:
    flattened: dict[str, str] = {}
    for key, value in raw.items():
        normalized_key = _normalize_key(f"{prefix}.{key}" if prefix else str(key))
        if isinstance(value, dict):
            flattened.update(_flatten(value, normalized_key))
        elif isinstance(value, list):
            text = ", ".join(str(item).strip() for item in value if str(item).strip())
            if text:
                flattened[normalized_key] = text
        elif value is not None and str(value).strip():
            flattened[normalized_key] = str(value).strip()
    return flattened


def _first_value(
    values: dict[str, str],
    candidate_keys: tuple[str, ...],
    used_keys: set[str],
) -> str | None:
    for key, value in values.items():
        key_parts = key.split(".")
        if any(part in candidate_keys for part in key_parts):
            used_keys.add(key)
            return value
    return None


def _first_regex(
    values: dict[str, str],
    pattern: re.Pattern[str],
    used_keys: set[str],
) -> str | None:
    for key, value in values.items():
        match = pattern.search(value)
        if match:
            used_keys.add(key)
            return match.group(0).strip()
    return None


def _normalize_key(value: str) -> str:
    return (
        value.strip()
        .lower()
        .replace("-", "_")
        .replace(" ", "_")
        .replace("ß", "ss")
    )


def _confidence(*values: str | None) -> float:
    present = sum(1 for value in values if value)
    return round(min(0.98, 0.2 + present * 0.13), 2)


def _lead_id(
    email: str | None,
    phone: str | None,
    name: str | None,
    address: str | None,
) -> str:
    source = "|".join(value or "" for value in (email, phone, name, address))
    digest = hashlib.sha256(source.lower().encode("utf-8")).hexdigest()
    return f"WEB-{digest[:10].upper()}"
