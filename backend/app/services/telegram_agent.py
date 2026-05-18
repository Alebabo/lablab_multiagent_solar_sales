from __future__ import annotations

from typing import Any


SYSTEM_PROMPT = (
    "You are SolarPingu's Telegram Messenger Agent. Reply as a concise text chat "
    "agent, mirror the customer's language, and use the current lead context."
)


async def generate_reply(
    *,
    lead: dict[str, Any],
    session: dict[str, Any],
    text: str,
    lang: str,
) -> str:
    normalized = text.lower()
    if lang == "de":
        return _reply_de(lead, session, normalized)
    return _reply_en(lead, session, normalized)


def _reply_de(lead: dict[str, Any], session: dict[str, Any], normalized: str) -> str:
    name = str(lead.get("businessName") or lead.get("name") or "Ihrem Projekt")
    kwp = _kwp(lead)
    if any(token in normalized for token in ("preis", "kost", "teuer", "finanz")):
        return (
            f"Fuer {name} wuerden wir zuerst die Wirtschaftlichkeit pruefen. "
            f"Die aktuelle Einschaetzung liegt bei etwa {kwp:.1f} kWp. "
            "Ich kann danach eine kurze Angebotseinschaetzung und die naechsten Schritte vorbereiten."
        )
    if any(token in normalized for token in ("termin", "wann", "zeit", "call", "anruf")):
        return (
            "Wir koennen den naechsten Schritt per Telegram klaeren und danach einen passenden "
            "Beratungstermin oder Vor-Ort-Termin koordinieren. Welche Tageszeit passt am besten?"
        )
    if any(token in normalized for token in ("speicher", "batter", "wallbox", "auto")):
        return (
            "Speicher und Wallbox koennen wir als Option mitrechnen. Sinnvoll ist der Vergleich "
            "PV-only gegen PV mit Speicher, damit der Mehrwert klar wird."
        )
    return (
        f"Danke, ich habe den Kontext zu {name}. Ich kann Fragen zu Solar-Potenzial, Kosten, "
        "Speicher oder dem naechsten Termin beantworten. Was ist gerade der wichtigste Punkt?"
    )


def _reply_en(lead: dict[str, Any], session: dict[str, Any], normalized: str) -> str:
    name = str(lead.get("businessName") or lead.get("name") or "your project")
    kwp = _kwp(lead)
    if any(token in normalized for token in ("price", "cost", "expensive", "finance")):
        return (
            f"For {name}, I would first check the business case. The current estimate is "
            f"around {kwp:.1f} kWp. I can then prepare a short offer estimate and next steps."
        )
    if any(token in normalized for token in ("appointment", "when", "time", "call")):
        return (
            "We can clarify the next step here in Telegram and then coordinate a consultation "
            "or installer appointment. What time of day works best?"
        )
    if any(token in normalized for token in ("battery", "storage", "wallbox", "ev")):
        return (
            "Battery storage and EV charging can be compared as options. The useful view is "
            "PV-only versus PV with storage, so the added value is clear."
        )
    return (
        f"Thanks, I have the context for {name}. I can answer questions about solar potential, "
        "costs, storage, or the next appointment. What matters most right now?"
    )


def _kwp(lead: dict[str, Any]) -> float:
    solar = lead.get("solar") if isinstance(lead.get("solar"), dict) else {}
    value = solar.get("estimatedKwPeak") or lead.get("estimatedKwPeak") or 0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
