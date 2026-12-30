# -*- coding: utf-8 -*-
"""
Pure-Python HTTP client for the eRechnungsAmpel API (https://api.erechnungsampel.de).

Kept independent of Odoo ORM imports so every edge case (media-type detection,
10 MiB guard, RFC 9457 error decoding, 402 billing hint, rule documentation URL
sanitization, and attachment selection) can be unit-tested with standard Python.
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlparse

import requests

DEFAULT_BASE_URL = "https://api.erechnungsampel.de"
MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MiB API limit
DEFAULT_TIMEOUT_SECONDS = 45
USER_AGENT = "eRechnungsAmpel-Odoo/1.1.1"

_PDF_MAGIC = b"%PDF-"
_RULE_DOC_HOSTS = {"erechnungsampel.de", "www.erechnungsampel.de"}
_ALLOWED_TRAFFIC_LIGHTS = {"green", "yellow", "red"}
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class ERechnungsAmpelError(Exception):
    """Structured error raised when an eRechnungsAmpel API request fails."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: str = "",
        detail: str = "",
        request_id: str = "",
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.detail = detail
        self.request_id = request_id


def normalize_base_url(raw: str | None) -> str:
    """Normalizes the API base URL, falling back to https://api.erechnungsampel.de."""
    cleaned = (raw or "").strip().rstrip("/")
    if not cleaned:
        return DEFAULT_BASE_URL
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return DEFAULT_BASE_URL
    return cleaned


def validate_base_url(raw: str | None) -> str:
    """Strictly validates an API base URL for settings storage (HTTPS required, except localhost)."""
    cleaned = (raw or "").strip().rstrip("/")
    if not cleaned:
        return DEFAULT_BASE_URL
    parsed = urlparse(cleaned)
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https" and parsed.netloc:
        return cleaned
    if parsed.scheme == "http" and host in ("localhost", "127.0.0.1"):
        return cleaned
    raise ERechnungsAmpelError(
        "API Base URL must use HTTPS (default: https://api.erechnungsampel.de).",
        code="invalid_base_url",
    )


def normalize_language(raw: str | None) -> str:
    """Normalizes Accept-Language header to 'de' or 'en'."""
    val = (raw or "de").strip().lower()
    return "en" if val.startswith("en") else "de"


def mask_api_key(api_key: str | None) -> str:
    """Masks an API key so plaintext secrets never appear in UI hints or logs."""
    key = (api_key or "").strip()
    if len(key) <= 8:
        return "••••••••" if key else ""
    return f"{key[:4]}••••••••{key[-4:]}"


def detect_media_type(payload: bytes, filename: str = "") -> str:
    """
    Detects 'application/pdf' or 'application/xml' from file bytes (and filename).

    Raises ERechnungsAmpelError for empty payloads, oversized files (> 10 MiB),
    or unsupported binary formats.
    """
    if not payload:
        raise ERechnungsAmpelError("The invoice file is empty.", code="empty_file")
    if len(payload) > MAX_FILE_BYTES:
        raise ERechnungsAmpelError(
            "The invoice file exceeds the 10 MiB API limit.",
            code="file_too_large",
        )

    if payload.startswith(_PDF_MAGIC):
        return "application/pdf"

    # Strip UTF-8 BOM and leading whitespace to inspect XML prologue/root tag.
    head = payload[:512]
    if head.startswith(b"\xef\xbb\xbf"):
        head = head[3:]
    stripped = head.lstrip()
    if stripped.startswith(b"<?xml") or stripped.startswith(b"<"):
        return "application/xml"

    lower_name = (filename or "").strip().lower()
    if lower_name.endswith(".pdf"):
        raise ERechnungsAmpelError(
            "File has a .pdf extension but does not start with a valid PDF header.",
            code="unsupported_media_type",
        )
    raise ERechnungsAmpelError(
        "Unsupported file format. Upload an XRechnung XML or ZUGFeRD / Factur-X PDF file.",
        code="unsupported_media_type",
    )


def sanitize_doc_url(raw_url: str | None) -> str:
    """Allows only HTTPS rule documentation links on erechnungsampel.de."""
    if not raw_url:
        return ""
    candidate = str(raw_url).strip()
    parsed = urlparse(candidate)
    if parsed.scheme != "https" or parsed.netloc.lower() not in _RULE_DOC_HOSTS:
        return ""
    return candidate


def sanitize_pdf_filename(source_name: str, fallback: str = "e-rechnung-readable.pdf") -> str:
    """Builds a safe readable PDF filename from an invoice or attachment name."""
    base = (source_name or "").strip()
    if base:
        base = re.sub(r"\.(xml|pdf)$", "", base, flags=re.IGNORECASE)
        base = _SAFE_FILENAME_RE.sub("_", base).strip("._")
    if not base:
        return fallback
    return f"{base}_readable.pdf"


def extract_invoice_summary(invoice: Any) -> dict[str, str]:
    """Extracts flat display fields from the nested /v1/validate invoice object."""
    if not isinstance(invoice, dict):
        return {
            "number": "",
            "issue_date": "",
            "seller_name": "",
            "buyer_name": "",
            "gross_total": "",
        }
    seller = invoice.get("seller")
    buyer = invoice.get("buyer")
    totals = invoice.get("totals")

    seller_name = seller.get("name") if isinstance(seller, dict) else seller
    buyer_name = buyer.get("name") if isinstance(buyer, dict) else buyer
    gross = totals.get("gross") if isinstance(totals, dict) else invoice.get("gross_total")
    currency = str(invoice.get("currency") or "").strip()
    gross_str = f"{gross} {currency}".strip() if gross not in (None, "") else ""

    return {
        "number": str(invoice.get("number") or "").strip(),
        "issue_date": str(invoice.get("issue_date") or "").strip(),
        "seller_name": str(seller_name or "").strip(),
        "buyer_name": str(buyer_name or "").strip(),
        "gross_total": gross_str,
    }


def extract_checks_summary(checks: Any) -> dict[str, str]:
    """
    Normalizes the 4-layer `checks` object from /v1/validate:
    - IBAN check (ISO 13616 + Mod-97-10)
    - EU VAT ID / VIES check (seller & buyer)
    - ZUGFeRD Visual PDF-vs-XML consistency check (Sichtbild-Abgleich)
    """
    out = {
        "iban_status": "",
        "iban_summary": "",
        "vies_status": "",
        "vies_summary": "",
        "visual_status": "",
        "visual_summary": "",
    }
    if not isinstance(checks, dict):
        return out

    # Layer 2: IBAN check
    iban = checks.get("iban")
    if isinstance(iban, dict):
        st = str(iban.get("status") or "").strip().lower()
        val = str(iban.get("iban") or "").strip()
        if st:
            out["iban_status"] = st
            masked = f"{val[:4]}…{val[-4:]}" if len(val) > 10 else val
            out["iban_summary"] = f"{st} ({masked})" if masked else st

    # Layer 3: EU VAT ID / VIES checks
    vat_ids = checks.get("vat_ids")
    if isinstance(vat_ids, list) and vat_ids:
        parts = []
        statuses = []
        for entry in vat_ids:
            if not isinstance(entry, dict):
                continue
            role = str(entry.get("role") or "").strip()
            vid = str(entry.get("vat_id") or "").strip()
            st = str(entry.get("status") or "").strip().lower()
            if st:
                statuses.append(st)
            if vid and st:
                label = f"{role}: {vid} ({st})" if role else f"{vid} ({st})"
                parts.append(label)
        if any(s in ("invalid", "invalid_format") for s in statuses):
            out["vies_status"] = "invalid"
        elif any(s == "valid" for s in statuses):
            out["vies_status"] = "valid"
        elif any(s == "unavailable" for s in statuses):
            out["vies_status"] = "unavailable"
        elif any(s == "format_valid" for s in statuses):
            out["vies_status"] = "format_valid"
        elif statuses:
            out["vies_status"] = statuses[0]
        out["vies_summary"] = " · ".join(parts)

    # Layer 4: ZUGFeRD Visual PDF-vs-XML check
    visual = checks.get("visual")
    if isinstance(visual, dict):
        vst = str(visual.get("status") or "").strip().lower()
        fields_list = visual.get("fields")
        mismatches = []
        if isinstance(fields_list, list):
            for f in fields_list:
                if isinstance(f, dict) and str(f.get("status") or "").lower() not in ("match", "ok", "matched"):
                    name = str(f.get("bt") or f.get("field") or "").strip()
                    if name:
                        mismatches.append(name)
        out["visual_status"] = vst
        if mismatches:
            out["visual_summary"] = f"{vst} (diff: {', '.join(mismatches)})"
        elif vst:
            out["visual_summary"] = vst

    return out


_EMAIL_SIMPLE_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_inbox_email(raw: str | None) -> str:
    """Validates and normalizes a configured eRechnungsAmpel Inbox email address."""
    val = (raw or "").strip().lower()
    if not val:
        return ""
    if not _EMAIL_SIMPLE_RE.match(val):
        raise ERechnungsAmpelError(
            "Invalid eRechnungsAmpel Inbox email address. Expected format: <address>@eingang.erechnungsampel.de.",
            code="invalid_inbox_email",
        )
    return val


def parse_rfc9457_error(
    status_code: int,
    raw_body: bytes | str,
    headers: dict[str, Any] | None = None,
    *,
    language: str = "en",
) -> ERechnungsAmpelError:
    """Parses RFC 9457 Problem JSON returned by api.erechnungsampel.de."""
    req_id = ""
    if headers:
        for k, v in headers.items():
            if str(k).lower() == "x-request-id" and v:
                req_id = str(v).strip()
                break

    text = raw_body.decode("utf-8", "replace") if isinstance(raw_body, bytes) else str(raw_body or "")
    code = ""
    detail = ""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        data = None

    if isinstance(data, dict):
        code = str(data.get("code") or "").strip()
        detail = str(data.get("detail") or data.get("title") or "").strip()
        if data.get("request_id"):
            req_id = str(data["request_id"]).strip()

    message = detail or f"eRechnungsAmpel API returned HTTP {status_code}."
    if status_code == 402 or code == "insufficient_credits":
        hint = (
            "Prüfen Sie Ihr Guthaben unter https://erechnungsampel.de/dashboard/billing."
            if language == "de"
            else "Check your credit balance at https://erechnungsampel.de/dashboard/billing."
        )
        if hint not in message:
            message = f"{message} {hint}".strip()
    elif status_code == 401:
        hint = (
            "Prüfen Sie unter https://erechnungsampel.de/dashboard/keys, welcher Schlüssel "
            "aktiv ist. Tragen Sie diesen Schlüssel in Odoo ein."
            if language == "de"
            else "Check which key is active at https://erechnungsampel.de/dashboard/keys "
            "and enter it in Odoo."
        )
        if hint not in message:
            message = f"{message} {hint}".strip()

    return ERechnungsAmpelError(
        message,
        status_code=status_code,
        code=code or f"http_{status_code}",
        detail=detail,
        request_id=req_id,
    )


def select_best_einvoice_attachment(candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
    """
    Picks the best candidate e-invoice attachment from a list of attachment metadata dicts:
    each dict contains {'id': int, 'name': str, 'mimetype': str, 'priority': int (optional)}.

    Preference order:
    1. Explicit EDI XML attachment (priority >= 100, e.g. ubl_cii_xml_id)
    2. XML attachments matching xrechnung / factur-x / zugferd / ubl / cii / einvoice
    3. Any other XML attachment
    4. Explicit invoice PDF report (priority >= 50, e.g. invoice_pdf_report_id — ZUGFeRD hybrid PDF)
    5. Any other PDF attachment (e.g. incoming ZUGFeRD vendor bill)
    """
    if not candidates:
        return None

    def score(item: dict[str, Any]) -> tuple[int, int]:
        name = str(item.get("name") or "").lower()
        mime = str(item.get("mimetype") or "").lower()
        explicit = int(item.get("priority") or 0)
        is_xml = name.endswith(".xml") or "xml" in mime
        is_pdf = name.endswith(".pdf") or mime == "application/pdf"
        has_einvoice_kw = any(
            kw in name for kw in ("xrechnung", "factur-x", "zugferd", "ubl", "cii", "en16931", "erechnung")
        )
        # Skip our own rendered readable PDFs so re-validation never loops on them!
        if name.endswith("_readable.pdf") or "erechnungsampel" in name:
            return (-100, int(item.get("id") or 0))
        if explicit >= 100 and is_xml:
            return (100, int(item.get("id") or 0))
        if is_xml and has_einvoice_kw:
            return (90, int(item.get("id") or 0))
        if is_xml:
            return (80, int(item.get("id") or 0))
        if explicit >= 50 and is_pdf:
            return (60, int(item.get("id") or 0))
        if is_pdf and has_einvoice_kw:
            return (55, int(item.get("id") or 0))
        if is_pdf:
            return (40, int(item.get("id") or 0))
        return (-1, int(item.get("id") or 0))

    best = max(candidates, key=score)
    if score(best)[0] < 0:
        return None
    return best


class ERechnungsAmpelClient:
    """Stateless client wrapping /v1/account, /v1/validate, and /v1/visualize."""

    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        language: str = "de",
        timeout: int = DEFAULT_TIMEOUT_SECONDS,
        session: Any = None,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.base_url = normalize_base_url(base_url)
        self.language = normalize_language(language)
        self.timeout = max(5, int(timeout))
        self._session = session or requests

    def _require_key(self) -> str:
        if not self.api_key:
            raise ERechnungsAmpelError(
                "Kein API-Schlüssel eingerichtet. Tragen Sie unter Buchhaltung → Konfiguration → "
                "Einstellungen → eRechnungsAmpel einen aktiven Schlüssel ein. "
                "Ihre Schlüssel finden Sie unter https://erechnungsampel.de/dashboard/keys."
                if self.language == "de"
                else "No API key configured. Enter an active key in Accounting → Configuration → "
                "Settings → eRechnungsAmpel. Find your keys at https://erechnungsampel.de/dashboard/keys.",
                code="missing_api_key",
            )
        return self.api_key

    def _base_headers(self, accept: str = "application/json") -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._require_key()}",
            "Accept": accept,
            "Accept-Language": self.language,
            "User-Agent": USER_AGENT,
        }

    def get_account(self) -> dict[str, Any]:
        """Calls GET /v1/account (0 credits) to verify the key and fetch plan & balance."""
        url = f"{self.base_url}/v1/account"
        try:
            resp = self._session.get(
                url,
                headers=self._base_headers("application/json"),
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise ERechnungsAmpelError(
                f"Network error contacting {self.base_url}: {exc}",
                code="network_error",
            ) from exc

        if resp.status_code >= 400:
            raise parse_rfc9457_error(
                resp.status_code, resp.content, dict(resp.headers), language=self.language
            )

        try:
            data = resp.json()
        except ValueError as exc:
            raise ERechnungsAmpelError(
                "Unexpected non-JSON response from /v1/account.",
                status_code=resp.status_code,
                code="invalid_json",
            ) from exc
        # Uma resposta incompleta não comprova saldo zero nem um plano Free.
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("plan"), str)
            or not data["plan"].strip()
            or type(data.get("credits")) is not int
            or data["credits"] < 0
            or not isinstance(data.get("tariffs", {}), dict)
        ):
            raise ERechnungsAmpelError(
                "Unexpected account response schema from eRechnungsAmpel API.",
                status_code=resp.status_code,
                code="invalid_schema",
            )
        return data

    def validate_invoice(
        self,
        payload: bytes,
        filename: str = "",
        *,
        check_vies: bool = False,
    ) -> dict[str, Any]:
        """
        Calls POST /v1/validate with raw XML or PDF bytes and returns a normalized
        4-layer validation report (KoSIT + IBAN + EU VAT/VIES + ZUGFeRD Visual check).
        Never marks a rejected ('red') invoice as valid.
        """
        media_type = detect_media_type(payload, filename=filename)
        headers = self._base_headers("application/json")
        headers["Content-Type"] = media_type
        url = f"{self.base_url}/v1/validate"
        if check_vies:
            headers["X-Erechnung-Check-Vies"] = "1"
            url = f"{url}?check_vies=true"

        try:
            resp = self._session.post(
                url,
                headers=headers,
                data=payload,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise ERechnungsAmpelError(
                f"Network error contacting {self.base_url}: {exc}",
                code="network_error",
            ) from exc

        if resp.status_code >= 400:
            raise parse_rfc9457_error(
                resp.status_code, resp.content, dict(resp.headers), language=self.language
            )

        try:
            raw = resp.json()
        except ValueError as exc:
            raise ERechnungsAmpelError(
                "Unexpected non-JSON response from /v1/validate.",
                status_code=resp.status_code,
                code="invalid_json",
            ) from exc

        if not isinstance(raw, dict):
            raise ERechnungsAmpelError(
                "Unexpected validation report structure.",
                status_code=resp.status_code,
                code="invalid_schema",
            )

        # Fail-loud guarantee: unknown or missing traffic_light defaults to 'red'.
        raw_light = str(raw.get("traffic_light") or "red").strip().lower()
        traffic_light = raw_light if raw_light in _ALLOWED_TRAFFIC_LIGHTS else "red"

        normalized_findings: list[dict[str, str]] = []
        raw_violations = raw.get("violations")
        if isinstance(raw_violations, list):
            for entry in raw_violations:
                if not isinstance(entry, dict):
                    continue
                sev_raw = str(entry.get("severity") or "error").strip().lower()
                severity = "warning" if sev_raw == "warning" else "error"
                msg = str(entry.get("message") or entry.get("original_message") or "").strip()
                normalized_findings.append(
                    {
                        "rule": str(entry.get("rule") or "").strip(),
                        "severity": severity,
                        "field": str(entry.get("field") or "").strip(),
                        "message": msg,
                        "doc_url": sanitize_doc_url(entry.get("doc_url")),
                    }
                )

        # Fail-loud consistency: if any error finding exists, never report green.
        error_count = sum(1 for f in normalized_findings if f["severity"] == "error")
        warning_count = sum(1 for f in normalized_findings if f["severity"] == "warning")
        if error_count > 0:
            traffic_light = "red"

        req_id = str(raw.get("request_id") or resp.headers.get("X-Request-Id") or "").strip()
        invoice = raw.get("invoice") if isinstance(raw.get("invoice"), dict) else {}
        checks_summary = extract_checks_summary(raw.get("checks"))

        return {
            "traffic_light": traffic_light,
            "format": str(raw.get("format") or "").strip(),
            "profile": str(raw.get("profile") or "").strip(),
            "rules_version": str(raw.get("rules_version") or "").strip(),
            "duration_ms": int(raw.get("duration_ms") or 0),
            "request_id": req_id,
            "error_count": error_count,
            "warning_count": warning_count,
            "violations": normalized_findings,
            "invoice": invoice,
            "checks": checks_summary,
        }

    def visualize_invoice(self, payload: bytes, filename: str = "") -> dict[str, Any]:
        """Calls POST /v1/visualize and returns readable PDF bytes + validation headers."""
        media_type = detect_media_type(payload, filename=filename)
        headers = self._base_headers("application/pdf")
        headers["Content-Type"] = media_type
        url = f"{self.base_url}/v1/visualize"

        try:
            resp = self._session.post(
                url,
                headers=headers,
                data=payload,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise ERechnungsAmpelError(
                f"Network error contacting {self.base_url}: {exc}",
                code="network_error",
            ) from exc

        if resp.status_code >= 400:
            raise parse_rfc9457_error(
                resp.status_code, resp.content, dict(resp.headers), language=self.language
            )

        pdf_bytes = resp.content or b""
        if not pdf_bytes.startswith(_PDF_MAGIC):
            raise ERechnungsAmpelError(
                "The eRechnungsAmpel API did not return a valid PDF document.",
                status_code=resp.status_code,
                code="invalid_pdf",
            )

        return {
            "pdf_bytes": pdf_bytes,
            "filename": sanitize_pdf_filename(filename),
            "traffic_light": str(resp.headers.get("X-Erechnung-Traffic-Light") or "").strip().lower(),
            "format": str(resp.headers.get("X-Erechnung-Format") or "").strip(),
            "profile": str(resp.headers.get("X-Erechnung-Profile") or "").strip(),
            "request_id": str(resp.headers.get("X-Request-Id") or "").strip(),
        }
