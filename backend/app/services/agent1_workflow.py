from __future__ import annotations

import json
import struct
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx

from app.config import get_settings
from app.models import FinderLead, ProjectDecision


class Agent1WorkflowStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or Path(__file__).resolve().parents[2] / "runtime" / "agent1_workflows.json"

    def save(self, lead_id: str, record: dict[str, Any]) -> None:
        records = self.load_all()
        records[lead_id] = {**record, "updatedAt": _now()}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"workflows": records}, indent=2), encoding="utf-8")

    def get(self, lead_id: str) -> dict[str, Any] | None:
        record = self.load_all().get(lead_id)
        return record if isinstance(record, dict) else None

    def load_all(self) -> dict[str, dict[str, Any]]:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except Exception as exc:
            print(f"Could not load Agent 1 workflows: {exc}")
            return {}
        workflows = payload.get("workflows", payload)
        return workflows if isinstance(workflows, dict) else {}


def create_agent1_workflow_record(
    *,
    lead: FinderLead,
    decision: ProjectDecision,
    public_base_url: str | None,
) -> dict[str, Any]:
    offer = create_offer(lead=lead, decision=decision)
    lead_id = lead.leadId
    offer_pdf_url = f"{(public_base_url or '').rstrip()}/api/leads/{lead_id}/offer.pdf" if public_base_url else f"/api/leads/{lead_id}/offer.pdf"
    handoff = {
        "source": "solar-lead-hub-agent1",
        "lead": lead.model_dump(mode="json"),
        "solarEnrichment": decision.model_dump(mode="json"),
        "offer": offer,
        "offerPdfUrl": offer_pdf_url,
        "demoUrl": f"{(public_base_url or '').rstrip()}/demo/{lead_id}" if public_base_url else f"/demo/{lead_id}",
        "createdAt": _now(),
    }
    qualification = {
        "status": "offer_ready",
        "summary": (
            f"{lead.businessName}: {decision.estimatedKwPeak:.1f} kWp, "
            f"{decision.yearlyEnergyKwh} kWh/Jahr, Entscheidung {decision.decision.value}."
        ),
        "nextAction": decision.nextAction.value,
        "callRecommended": bool(lead.phone),
        "missing": [field for field, value in {"phone": lead.phone, "address": lead.address}.items() if not value],
    }
    return {
        "leadId": lead_id,
        "status": "hub_offer_ready",
        "lead": lead.model_dump(mode="json"),
        "solar": decision.model_dump(mode="json"),
        "offer": offer,
        "handoff": handoff,
        "agent1Qualification": qualification,
        "offerPdfUrl": offer_pdf_url,
        "offerPdfLocalUrl": f"/api/leads/{lead_id}/offer.pdf",
        "createdAt": _now(),
        "updatedAt": _now(),
    }


def create_offer(*, lead: FinderLead, decision: ProjectDecision) -> dict[str, Any]:
    offer_id = f"OFF-{uuid4().hex[:8].upper()}"
    package_name = "SolarPingu Smart PV Package"
    if decision.estimatedKwPeak >= 100:
        package_name = "SolarPingu Commercial PV Package"
    elif lead.leadType.value == "B2C":
        package_name = "SolarPingu Home PV Package"
    return {
        "offerId": offer_id,
        "leadId": lead.leadId,
        "packageName": package_name,
        "systemSizeKwp": round(decision.estimatedKwPeak, 1),
        "yearlyEnergyKwh": decision.yearlyEnergyKwh,
        "includesBattery": "speicher" in lead.qualificationReason.lower(),
        "priceRange": {
            "min": decision.estimatedPriceMin,
            "max": decision.estimatedPriceMax,
            "currency": "EUR",
        },
        "annualSavingsEstimate": decision.annualSavingsEstimate,
        "paybackYears": decision.paybackYears,
        "valuePitch": [
            "Solar potential and financial viability were pre-checked automatically.",
            "The price range is based on roof potential, system size, and current assumptions.",
            "Structural details, meter cabinet, and shading will be validated in the consultation.",
        ],
        "solutions": _build_solution_lines(lead=lead, decision=decision),
        "assumptions": [
            f"{decision.panelCount} panels at {decision.panelCapacityWatts:.0f} Wp assumed.",
            f"Estimated annual production: {decision.yearlyEnergyKwh} kWh.",
            f"Indicative payback period: {decision.paybackYears:.1f} years.",
        ],
        "nextSteps": [
            "Qualify the lead by phone or Telegram.",
            "Validate roof and consumption data.",
            "Confirm and send the final installer proposal.",
        ],
    }


def render_offer_pdf_bytes(record: dict[str, Any]) -> bytes:
    lead = record.get("lead") or {}
    solar = record.get("solar") or record.get("solarEnrichment") or {}
    offer = record.get("offer") or {}
    price = offer.get("priceRange") or {}
    roof_image = _load_offer_image(lead.get("roofImageUrl") or solar.get("roofImageUrl"), solar)
    stats = [
        ("System size", f"{_num(offer.get('systemSizeKwp'))} kWp"),
        ("Annual yield", f"{_int(offer.get('yearlyEnergyKwh'))} kWh"),
        ("Annual savings", f"{_int(offer.get('annualSavingsEstimate'))} EUR"),
        ("Payback", f"{_num(offer.get('paybackYears'))} years"),
    ]
    price_range = f"{_int(price.get('min'))} - {_int(price.get('max'))} {price.get('currency') or 'EUR'}"
    content = _offer_pdf_content_stream(
        lead=lead,
        solar=solar,
        offer=offer,
        stats=stats,
        price_range=price_range,
        has_image=roof_image is not None,
    )
    return _pdf_document(content, roof_image)


def _build_solution_lines(*, lead: FinderLead, decision: ProjectDecision) -> list[str]:
    reason = lead.qualificationReason.lower()
    solutions = [
        f"PV system of approximately {decision.estimatedKwPeak:.1f} kWp for this site.",
        "Automated roof and financial viability check as the proposal baseline.",
    ]
    if "speicher" in reason:
        solutions.append("Include battery storage in the proposal.")
    else:
        solutions.append("Review battery storage as an option during the consultation.")
    if "telefon" in reason or lead.phone:
        solutions.append("Phone qualification and appointment coordination by Agent 1.")
    if decision.nextAction:
        solutions.append("Final installer quote after consumption and roof validation.")
    return solutions


def _offer_pdf_content_stream(
    *,
    lead: dict[str, Any],
    solar: dict[str, Any],
    offer: dict[str, Any],
    stats: list[tuple[str, str]],
    price_range: str,
    has_image: bool,
) -> bytes:
    image_x = 318
    image_y = 574
    image_w = 235
    image_h = 148
    ops: list[str] = [
        "0.047 0.243 0.292 rg",
        "0 742 595 100 re f",
        "1 1 1 rg",
        "BT /F2 24 Tf 42 795 Td (SolarPingu Proposal) Tj ET",
        f"BT /F1 10 Tf 42 775 Td ({_pdf_escape(str(offer.get('offerId') or 'Preliminary proposal'))}) Tj ET",
        "0.925 0.965 0.945 rg",
        "0 724 595 18 re f",
        "0.047 0.243 0.292 rg",
        f"BT /F1 10 Tf 42 730 Td ({_pdf_escape(str(lead.get('businessName') or lead.get('leadId') or 'Lead'))}) Tj ET",
        "0.08 0.08 0.08 rg",
        f"BT /F2 14 Tf 42 690 Td ({_pdf_escape(_english_package_name(offer.get('packageName')))}) Tj ET",
        f"BT /F1 10 Tf 42 672 Td (Address: {_pdf_escape(str(lead.get('address') or 'pending'))}) Tj ET",
        f"BT /F1 10 Tf 42 657 Td (Site: {_pdf_escape(str(solar.get('formattedAddress') or solar.get('inputAddress') or 'under review'))}) Tj ET",
    ]
    if has_image:
        ops.extend(
            [
                "q",
                f"{image_w} 0 0 {image_h} {image_x} {image_y} cm",
                "/Im1 Do",
                "Q",
                "0.047 0.243 0.292 RG",
                f"{image_x} {image_y} {image_w} {image_h} re S",
                "0.25 0.25 0.25 rg",
                f"BT /F1 8 Tf {image_x} {image_y - 12} Td (Actual roof image from Agent 2 / Google Maps Static) Tj ET",
            ]
        )
    else:
        ops.extend(
            [
                "0.94 0.94 0.90 rg",
                f"{image_x} {image_y} {image_w} {image_h} re f",
                "0.30 0.30 0.30 rg",
                f"BT /F1 10 Tf {image_x + 24} {image_y + 72} Td (Roof image unavailable) Tj ET",
            ]
        )

    x_positions = [42, 176, 310, 444]
    for index, ((label, value), x) in enumerate(zip(stats, x_positions)):
        shade = 0.98 if index % 2 == 0 else 0.94
        ops.extend(
            [
                f"{shade} {shade} {shade} rg",
                f"{x} 526 108 60 re f",
                "0.047 0.243 0.292 rg",
                f"BT /F2 17 Tf {x + 10} 560 Td ({_pdf_escape(value)}) Tj ET",
                "0.25 0.25 0.25 rg",
                f"BT /F1 8 Tf {x + 10} 542 Td ({_pdf_escape(label)}) Tj ET",
            ]
        )

    _append_text_block(ops, 42, 492, "Indicative price range", [price_range], font_size=18, leading=22)
    _append_text_block(
        ops,
        42,
        444,
        "Recommended solution",
        [f"- {line}" for line in _english_offer_lines(offer.get("solutions"), "The site is suitable for a tailored PV proposal.")],
        font_size=10,
        leading=14,
    )
    _append_text_block(
        ops,
        42,
        312,
        "Assumptions & estimates",
        [f"- {line}" for line in _english_offer_lines(offer.get("assumptions"), "Final values depend on roof validation and consumption data.")],
        font_size=10,
        leading=14,
    )
    _append_text_block(
        ops,
        42,
        210,
        "Next steps",
        [f"- {line}" for line in _english_offer_lines(offer.get("nextSteps"), "Confirm the technical details and send the final installer quote.")],
        font_size=10,
        leading=14,
    )
    ops.extend(
        [
            "0.047 0.243 0.292 rg",
            "42 54 511 2 re f",
            "0.30 0.30 0.30 rg",
            "BT /F1 8 Tf 42 38 Td (Preliminary automated estimate. Final pricing requires technical validation.) Tj ET",
        ]
    )
    return "\n".join(ops).encode("latin-1", errors="replace")


def _append_text_block(
    ops: list[str],
    x: int,
    y: int,
    heading: str,
    lines: list[str],
    *,
    font_size: int,
    leading: int,
) -> None:
    ops.extend(["0.047 0.243 0.292 rg", f"BT /F2 14 Tf {x} {y} Td ({_pdf_escape(heading)}) Tj ET"])
    current_y = y - 24
    for line in lines[:6]:
        wrapped = _wrap_text(str(line), 86)
        for part in wrapped[:3]:
            ops.extend(["0.12 0.12 0.12 rg", f"BT /F1 {font_size} Tf {x} {current_y} Td ({_pdf_escape(part)}) Tj ET"])
            current_y -= leading


def _pdf_document(content_stream: bytes, image: dict[str, Any] | None) -> bytes:
    resources = "/Font << /F1 4 0 R /F2 5 0 R >>"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    ]
    image_object_id = None
    image_object = None
    if image is not None:
        image_object_id = 7
        resources += f" /XObject << /Im1 {image_object_id} 0 R >>"
        image_object = _png_image_object(image)
    objects.extend(
        [
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << {resources} >> /Contents 6 0 R >>".encode("ascii"),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
            b"<< /Length " + str(len(content_stream)).encode("ascii") + b" >>\nstream\n" + content_stream + b"\nendstream",
        ]
    )
    if image_object is not None:
        objects.append(image_object)
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode("ascii"))
        pdf.extend(obj)
        pdf.extend(b"\nendobj\n")
    xref_at = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n".encode("ascii")
    )
    return bytes(pdf)


def _load_offer_image(image_url: object, solar: dict[str, Any]) -> dict[str, Any] | None:
    value = str(image_url or "")
    try:
        if value:
            from app.services.solar import SolarService

            cached_image = SolarService().get_cached_image_for_url(value)
            if cached_image is not None:
                parsed = _parse_image_for_pdf(cached_image.content, cached_image.media_type)
                if parsed is not None:
                    return parsed
        return _load_maps_static_roof_image(solar)
    except Exception as exc:
        print(f"Could not load offer image for PDF: {exc}")
        return None


def _load_maps_static_roof_image(solar: dict[str, Any]) -> dict[str, Any] | None:
    settings = get_settings()
    if not settings.maps_static_api_key:
        return None
    latitude = solar.get("latitude")
    longitude = solar.get("longitude")
    try:
        lat = float(latitude)
        lng = float(longitude)
    except (TypeError, ValueError):
        return None
    params = {
        "center": f"{lat},{lng}",
        "zoom": settings.google_maps_static_zoom,
        "size": settings.google_maps_static_size,
        "scale": settings.google_maps_static_scale,
        "maptype": "satellite",
        "format": "jpg",
        "key": settings.maps_static_api_key,
    }
    with httpx.Client(timeout=httpx.Timeout(settings.external_api_timeout_seconds), follow_redirects=True) as client:
        response = client.get(settings.google_maps_static_url, params=params)
        response.raise_for_status()
    return _parse_image_for_pdf(response.content, response.headers.get("content-type", "image/png"))


def _parse_image_for_pdf(content: bytes, media_type: str | None) -> dict[str, Any] | None:
    normalized = str(media_type or "").lower()
    if content.startswith(b"\x89PNG\r\n\x1a\n") or "png" in normalized:
        return _parse_png_for_pdf(content)
    if content.startswith(b"\xff\xd8") or "jpeg" in normalized or "jpg" in normalized:
        return _parse_jpeg_for_pdf(content)
    return None


def _parse_png_for_pdf(content: bytes) -> dict[str, Any] | None:
    if not content.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    pos = 8
    width = height = bit_depth = color_type = None
    palette = None
    idat = bytearray()
    while pos + 8 <= len(content):
        length = struct.unpack(">I", content[pos : pos + 4])[0]
        chunk_type = content[pos + 4 : pos + 8]
        data = content[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if chunk_type == b"IHDR":
            width, height, bit_depth, color_type, _, _, _ = struct.unpack(">IIBBBBB", data)
        elif chunk_type == b"IDAT":
            idat.extend(data)
        elif chunk_type == b"PLTE":
            palette = data
        elif chunk_type == b"IEND":
            break
    if not width or not height or bit_depth != 8 or color_type not in {0, 2, 3} or not idat:
        return None
    if color_type == 0:
        colors = 1
        color_space = b"/DeviceGray"
    elif color_type == 2:
        colors = 3
        color_space = b"/DeviceRGB"
    else:
        if not palette:
            return None
        colors = 1
        max_index = max(0, len(palette) // 3 - 1)
        color_space = b"[/Indexed /DeviceRGB " + str(max_index).encode("ascii") + b" <" + palette.hex().encode("ascii") + b">]"
    return {
        "width": width,
        "height": height,
        "colors": colors,
        "colorSpace": color_space,
        "data": bytes(idat),
        "filter": b"/FlateDecode",
        "decodeParms": f"/DecodeParms << /Predictor 15 /Colors {colors} /BitsPerComponent 8 /Columns {width} >> ".encode("ascii"),
    }


def _parse_jpeg_for_pdf(content: bytes) -> dict[str, Any] | None:
    size = _jpeg_size(content)
    if size is None:
        return None
    width, height, components = size
    color_space = b"/DeviceGray" if components == 1 else b"/DeviceRGB"
    return {
        "width": width,
        "height": height,
        "colors": components,
        "colorSpace": color_space,
        "data": content,
        "filter": b"/DCTDecode",
        "decodeParms": b"",
    }


def _jpeg_size(content: bytes) -> tuple[int, int, int] | None:
    pos = 2
    while pos + 9 < len(content):
        if content[pos] != 0xFF:
            pos += 1
            continue
        marker = content[pos + 1]
        pos += 2
        if marker in {0xD8, 0xD9}:
            continue
        if pos + 2 > len(content):
            return None
        length = struct.unpack(">H", content[pos : pos + 2])[0]
        if length < 2 or pos + length > len(content):
            return None
        if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
            components = content[pos + 7]
            height = struct.unpack(">H", content[pos + 3 : pos + 5])[0]
            width = struct.unpack(">H", content[pos + 5 : pos + 7])[0]
            return width, height, components
        pos += length
    return None


def _png_image_object(image: dict[str, Any]) -> bytes:
    data = image["data"]
    return (
        b"<< /Type /XObject /Subtype /Image "
        + f"/Width {image['width']} /Height {image['height']} ".encode("ascii")
        + b"/ColorSpace "
        + image["colorSpace"]
        + b" /BitsPerComponent 8 /Filter "
        + image.get("filter", b"/FlateDecode")
        + b" "
        + image.get("decodeParms", b"")
        + b"/Length "
        + str(len(data)).encode("ascii")
        + b" >>\nstream\n"
        + data
        + b"\nendstream"
    )


def _num(value: object) -> str:
    try:
        return f"{float(value):.1f}"
    except (TypeError, ValueError):
        return "0.0"


def _int(value: object) -> str:
    try:
        return f"{int(round(float(value))):,}".replace(",", ".")
    except (TypeError, ValueError):
        return "0"


def _wrap_text(value: str, max_chars: int) -> list[str]:
    words = value.split()
    lines: list[str] = []
    current = ""
    for word in words:
        if len(current) + len(word) + 1 > max_chars and current:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        lines.append(current)
    return lines or [""]


def _english_offer_lines(value: object, fallback: str) -> list[str]:
    if not isinstance(value, list):
        return [fallback]
    lines = [_translate_offer_line(str(item)) for item in value if str(item).strip()]
    return lines or [fallback]


def _translate_offer_line(value: str) -> str:
    replacements = {
        "Lead telefonisch oder per Telegram nachqualifizieren.": "Qualify the lead by phone or Telegram.",
        "Dach- und Verbrauchsdaten validieren.": "Validate roof and consumption data.",
        "Finales Angebot durch Installateur bestaetigen und versenden.": "Confirm and send the final installer proposal.",
        "Automatisierte Dach- und Wirtschaftlichkeitspruefung als Angebotsbasis.": "Automated roof and financial viability check as the proposal baseline.",
        "Batteriespeicher im Angebot beruecksichtigen.": "Include battery storage in the proposal.",
        "Speicher als Option im Beratungstermin pruefen.": "Review battery storage as an option during the consultation.",
        "Telefonische Nachqualifizierung und Terminabstimmung durch Agent 1.": "Phone qualification and appointment coordination by Agent 1.",
        "Finales Installateurangebot nach Verbrauchs- und Dachvalidierung.": "Final installer quote after consumption and roof validation.",
    }
    if value in replacements:
        return replacements[value]
    value = value.replace("Geschaetzte Jahresproduktion:", "Estimated annual production:")
    value = value.replace("Amortisation grob:", "Indicative payback period:")
    value = value.replace("Jahre", "years")
    value = value.replace("Module mit", "panels at")
    value = value.replace("angenommen.", "assumed.")
    value = value.replace("PV-Anlage mit ca.", "PV system of approximately")
    value = value.replace("fuer den Standort.", "for this site.")
    return value


def _english_package_name(value: object) -> str:
    name = str(value or "SolarPingu PV Package")
    return (
        name.replace("SolarPingu Smart PV Paket", "SolarPingu Smart PV Package")
        .replace("SolarPingu Gewerbe PV Paket", "SolarPingu Commercial PV Package")
        .replace("SolarPingu Home PV Paket", "SolarPingu Home PV Package")
        .replace("SolarPingu PV Paket", "SolarPingu PV Package")
    )


def _simple_pdf(lines: list[str]) -> bytes:
    text_ops = ["BT", "/F1 14 Tf", "50 790 Td"]
    for index, line in enumerate(_pdf_escape(line) for line in lines):
        if index:
            text_ops.append("0 -22 Td")
        text_ops.append(f"({line}) Tj")
    text_ops.append("ET")
    stream = "\n".join(text_ops).encode("latin-1", errors="replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode("ascii"))
        pdf.extend(obj)
        pdf.extend(b"\nendobj\n")
    xref_at = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n".encode("ascii")
    )
    return bytes(pdf)


def _pdf_escape(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
