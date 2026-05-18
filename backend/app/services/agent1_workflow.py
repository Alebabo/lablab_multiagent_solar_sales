from __future__ import annotations

import json
import struct
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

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
    package_name = "SolarPingu Smart PV Paket"
    if decision.estimatedKwPeak >= 100:
        package_name = "SolarPingu Gewerbe PV Paket"
    elif lead.leadType.value == "B2C":
        package_name = "SolarPingu Home PV Paket"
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
            "PV-Potenzial und Wirtschaftlichkeit wurden automatisiert vorgeprueft.",
            "Preisrange basiert auf Dachpotenzial, Systemgroesse und aktuellen Annahmen.",
            "Finale Statik, Zaehlerplatz und Verschattung werden im Termin validiert.",
        ],
        "solutions": _build_solution_lines(lead=lead, decision=decision),
        "assumptions": [
            f"{decision.panelCount} Module mit {decision.panelCapacityWatts:.0f} Wp angenommen.",
            f"Geschaetzte Jahresproduktion: {decision.yearlyEnergyKwh} kWh.",
            f"Amortisation grob: {decision.paybackYears:.1f} Jahre.",
        ],
        "nextSteps": [
            "Lead telefonisch oder per Telegram nachqualifizieren.",
            "Dach- und Verbrauchsdaten validieren.",
            "Finales Angebot durch Installateur bestaetigen und versenden.",
        ],
    }


def render_offer_pdf_bytes(record: dict[str, Any]) -> bytes:
    lead = record.get("lead") or {}
    solar = record.get("solar") or record.get("solarEnrichment") or {}
    offer = record.get("offer") or {}
    price = offer.get("priceRange") or {}
    roof_image = _load_roof_image(solar.get("roofImageUrl"))
    stats = [
        ("Anlagengroesse", f"{_num(offer.get('systemSizeKwp'))} kWp"),
        ("Jahresertrag", f"{_int(offer.get('yearlyEnergyKwh'))} kWh"),
        ("Ersparnis/Jahr", f"{_int(offer.get('annualSavingsEstimate'))} EUR"),
        ("Amortisation", f"{_num(offer.get('paybackYears'))} Jahre"),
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
        f"PV-Anlage mit ca. {decision.estimatedKwPeak:.1f} kWp fuer den Standort.",
        "Automatisierte Dach- und Wirtschaftlichkeitspruefung als Angebotsbasis.",
    ]
    if "speicher" in reason:
        solutions.append("Batteriespeicher im Angebot beruecksichtigen.")
    else:
        solutions.append("Speicher als Option im Beratungstermin pruefen.")
    if "telefon" in reason or lead.phone:
        solutions.append("Telefonische Nachqualifizierung und Terminabstimmung durch Agent 1.")
    if decision.nextAction:
        solutions.append("Finales Installateurangebot nach Verbrauchs- und Dachvalidierung.")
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
    ops: list[str] = [
        "0.047 0.243 0.292 rg",
        "0 742 595 100 re f",
        "1 1 1 rg",
        "BT /F2 24 Tf 42 795 Td (SolarPingu Angebot) Tj ET",
        f"BT /F1 10 Tf 42 775 Td ({_pdf_escape(str(offer.get('offerId') or 'Vorlaeufiges Angebot'))}) Tj ET",
        "0.925 0.965 0.945 rg",
        "0 724 595 18 re f",
        "0.047 0.243 0.292 rg",
        f"BT /F1 10 Tf 42 730 Td ({_pdf_escape(str(lead.get('businessName') or lead.get('leadId') or 'Lead'))}) Tj ET",
        "0.08 0.08 0.08 rg",
        f"BT /F2 14 Tf 42 690 Td ({_pdf_escape(str(offer.get('packageName') or 'SolarPingu PV Paket'))}) Tj ET",
        f"BT /F1 10 Tf 42 672 Td (Adresse: {_pdf_escape(str(lead.get('address') or 'offen'))}) Tj ET",
        f"BT /F1 10 Tf 42 657 Td (Standort: {_pdf_escape(str(solar.get('formattedAddress') or solar.get('inputAddress') or 'in Pruefung'))}) Tj ET",
    ]
    if has_image:
        ops.extend(
            [
                "q",
                "220 0 0 124 333 594 cm",
                "/Im1 Do",
                "Q",
                "0.047 0.243 0.292 RG",
                "333 594 220 124 re S",
                "0.25 0.25 0.25 rg",
                "BT /F1 8 Tf 333 582 Td (Standortbild / Dachumfeld aus Agent-2-Pruefung) Tj ET",
            ]
        )
    else:
        ops.extend(
            [
                "0.94 0.94 0.90 rg",
                "333 594 220 124 re f",
                "0.30 0.30 0.30 rg",
                "BT /F1 10 Tf 355 655 Td (Standortbild wird nachgeladen) Tj ET",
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

    _append_text_block(ops, 42, 492, "Preisindikation", [price_range], font_size=18, leading=22)
    _append_text_block(
        ops,
        42,
        444,
        "Empfohlene Loesungen",
        [f"- {line}" for line in offer.get("solutions", [])],
        font_size=11,
        leading=16,
    )
    _append_text_block(
        ops,
        42,
        312,
        "Annahmen & Estimates",
        [f"- {line}" for line in offer.get("assumptions", [])],
        font_size=11,
        leading=16,
    )
    _append_text_block(
        ops,
        42,
        210,
        "Naechste Schritte",
        [f"- {line}" for line in offer.get("nextSteps", [])],
        font_size=11,
        leading=16,
    )
    ops.extend(
        [
            "0.047 0.243 0.292 rg",
            "42 54 511 2 re f",
            "0.30 0.30 0.30 rg",
            "BT /F1 8 Tf 42 38 Td (Vorlaeufige automatisierte Schaetzung. Finale Preise nach technischer Validierung.) Tj ET",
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


def _load_roof_image(roof_image_url: object) -> dict[str, Any] | None:
    if not roof_image_url:
        return None
    try:
        from app.services.solar import SolarService

        cached_image = SolarService().get_cached_image_for_url(str(roof_image_url))
        if cached_image is None:
            return None
        return _parse_png_for_pdf(cached_image.content)
    except Exception as exc:
        print(f"Could not load roof image for offer PDF: {exc}")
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
    }


def _png_image_object(image: dict[str, Any]) -> bytes:
    data = image["data"]
    return (
        b"<< /Type /XObject /Subtype /Image "
        + f"/Width {image['width']} /Height {image['height']} ".encode("ascii")
        + b"/ColorSpace "
        + image["colorSpace"]
        + b" /BitsPerComponent 8 /Filter /FlateDecode "
        + f"/DecodeParms << /Predictor 15 /Colors {image['colors']} /BitsPerComponent 8 /Columns {image['width']} >> ".encode("ascii")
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
