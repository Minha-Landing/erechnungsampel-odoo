# -*- coding: utf-8 -*-
import importlib.util
import pathlib
import unittest

# Load pure-Python api_client module directly (without importing Odoo ORM).
_CLIENT_PATH = (
    pathlib.Path(__file__).resolve().parent.parent
    / "account_erechnungsampel"
    / "services"
    / "api_client.py"
)
_SPEC = importlib.util.spec_from_file_location("era_api_client", _CLIENT_PATH)
api_client = importlib.util.module_from_spec(_SPEC)
assert _SPEC and _SPEC.loader
_SPEC.loader.exec_module(api_client)


class _DummyResponse:
    def __init__(self, status_code: int, content: bytes, headers: dict | None = None):
        self.status_code = status_code
        self.content = content
        self.headers = headers or {}

    def json(self):
        import json

        return json.loads(self.content.decode("utf-8"))


class _DummySession:
    def __init__(self, response: _DummyResponse):
        self.response = response
        self.last_call = None

    def get(self, url, headers=None, timeout=None):
        self.last_call = ("GET", url, headers, None, timeout)
        return self.response

    def post(self, url, headers=None, data=None, timeout=None):
        self.last_call = ("POST", url, headers, data, timeout)
        return self.response


class TestApiClient(unittest.TestCase):
    def test_normalize_base_url(self):
        self.assertEqual(
            api_client.normalize_base_url(" https://api.erechnungsampel.de/// "),
            "https://api.erechnungsampel.de",
        )
        self.assertEqual(api_client.normalize_base_url(""), "https://api.erechnungsampel.de")
        self.assertEqual(
            api_client.normalize_base_url("ftp://evil.example"),
            "https://api.erechnungsampel.de",
        )

    def test_mask_api_key(self):
        self.assertEqual(api_client.mask_api_key("era_live_1234567890abcd"), "era_••••••••abcd")
        self.assertEqual(api_client.mask_api_key(""), "")

    def test_detect_media_type(self):
        self.assertEqual(api_client.detect_media_type(b"%PDF-1.7\n...", "inv.pdf"), "application/pdf")
        self.assertEqual(
            api_client.detect_media_type(b'<?xml version="1.0"?><Invoice/>', "inv.xml"),
            "application/xml",
        )
        self.assertEqual(
            api_client.detect_media_type(b"\xef\xbb\xbf  <rsm:CrossIndustryInvoice/>", "inv.xml"),
            "application/xml",
        )
        with self.assertRaises(api_client.ERechnungsAmpelError) as ctx_empty:
            api_client.detect_media_type(b"", "empty.xml")
        self.assertEqual(ctx_empty.exception.code, "empty_file")

        with self.assertRaises(api_client.ERechnungsAmpelError) as ctx_large:
            api_client.detect_media_type(b"<a/>" + b"x" * (10 * 1024 * 1024), "huge.xml")
        self.assertEqual(ctx_large.exception.code, "file_too_large")

        with self.assertRaises(api_client.ERechnungsAmpelError) as ctx_fake_pdf:
            api_client.detect_media_type(b"NOT_A_PDF", "fake.pdf")
        self.assertEqual(ctx_fake_pdf.exception.code, "unsupported_media_type")

    def test_sanitize_doc_url(self):
        self.assertEqual(
            api_client.sanitize_doc_url("https://erechnungsampel.de/regeln/br-de-15"),
            "https://erechnungsampel.de/regeln/br-de-15",
        )
        self.assertEqual(api_client.sanitize_doc_url("javascript:alert(1)"), "")
        self.assertEqual(api_client.sanitize_doc_url("https://evil.example/regeln/br-de-15"), "")

    def test_sanitize_pdf_filename(self):
        self.assertEqual(
            api_client.sanitize_pdf_filename("RE-2026-0101.xml"),
            "RE-2026-0101_readable.pdf",
        )
        self.assertEqual(
            api_client.sanitize_pdf_filename("../../evil file.pdf"),
            "evil_file_readable.pdf",
        )

    def test_extract_invoice_summary_nested_schema(self):
        summary = api_client.extract_invoice_summary(
            {
                "number": "RE-2026-0101",
                "issue_date": "2026-11-18",
                "currency": "EUR",
                "seller": {"name": "Muster Software GmbH"},
                "buyer": {"name": "Beispiel Handel AG"},
                "totals": {"net": "1380.00", "vat": "262.20", "gross": "1642.20"},
            }
        )
        self.assertEqual(
            summary,
            {
                "number": "RE-2026-0101",
                "issue_date": "2026-11-18",
                "seller_name": "Muster Software GmbH",
                "buyer_name": "Beispiel Handel AG",
                "gross_total": "1642.20 EUR",
            },
        )

    def test_credit_balance_must_come_from_the_api(self):
        for credits in (0, 15, 50, 500, 3000):
            with self.subTest(credits=credits):
                body = ('{"plan":"free","credits":%d}' % credits).encode()
                client = api_client.ERechnungsAmpelClient("example", session=_DummySession(_DummyResponse(200, body)))
                self.assertEqual(client.get_account()["credits"], credits)
        for body in (
            b'{"plan":"free"}', b'{"credits":15}', b'{"plan":"","credits":15}',
            b'{"plan":"free","credits":false}', b'{"plan":"free","credits":-1}',
            b'{"plan":"free","credits":15,"tariffs":"bad"}',
        ):
            with self.subTest(body=body):
                client = api_client.ERechnungsAmpelClient("example", session=_DummySession(_DummyResponse(200, body)))
                with self.assertRaises(api_client.ERechnungsAmpelError) as ctx:
                    client.get_account()
                self.assertEqual(ctx.exception.code, "invalid_schema")

    def test_unavailable_key_points_to_active_key_without_assuming_a_free_slot(self):
        for language, hint in (("de", "aktiv"), ("en", "active")):
            for key in ("", "sample-key"):
                with self.subTest(language=language, missing=not key):
                    session = _DummySession(_DummyResponse(401, b'{"code":"invalid_key"}'))
                    client = api_client.ERechnungsAmpelClient(key, language=language, session=session)
                    with self.assertRaises(api_client.ERechnungsAmpelError) as ctx:
                        client.get_account()
                    self.assertEqual(ctx.exception.code, "invalid_key" if key else "missing_api_key")
                    self.assertEqual(session.last_call is None, not key)
                    message = str(ctx.exception)
                    self.assertIn("/dashboard/keys", message)
                    self.assertIn(hint, message)
                    self.assertNotIn("sample-key", message)

    def test_parse_rfc9457_402_adds_billing_hint(self):
        err = api_client.parse_rfc9457_error(
            402,
            b'{"code":"insufficient_credits","detail":"Nicht genug Guthaben.","request_id":"req-402"}',
            headers={"X-Request-Id": "req-hdr"},
        )
        self.assertEqual(err.status_code, 402)
        self.assertEqual(err.code, "insufficient_credits")
        self.assertEqual(err.request_id, "req-402")
        self.assertIn("erechnungsampel.de/dashboard/billing", str(err))

    def test_select_best_einvoice_attachment_prioritizes_edi_and_skips_readable_pdf(self):
        # Should ignore previously rendered readable PDF and pick XRechnung XML.
        chosen = api_client.select_best_einvoice_attachment(
            [
                {"id": 1, "name": "INV_2026_001_readable.pdf", "mimetype": "application/pdf", "priority": 0},
                {"id": 2, "name": "INV_2026_001.pdf", "mimetype": "application/pdf", "priority": 50},
                {"id": 3, "name": "factur-x.xml", "mimetype": "application/xml", "priority": 0},
            ]
        )
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["id"], 3)

        # Should ignore readable PDF when it's the only attachment.
        only_rendered = api_client.select_best_einvoice_attachment(
            [{"id": 9, "name": "RE-1_readable.pdf", "mimetype": "application/pdf"}]
        )
        self.assertIsNone(only_rendered)

        # Explicit ubl_cii_xml_id wins over generic XML.
        chosen_edi = api_client.select_best_einvoice_attachment(
            [
                {"id": 4, "name": "other.xml", "mimetype": "application/xml", "priority": 0},
                {"id": 5, "name": "xrechnung.xml", "mimetype": "application/xml", "priority": 100},
            ]
        )
        self.assertEqual(chosen_edi["id"], 5)

    def test_validate_invoice_fail_loud_forces_red_on_error_findings(self):
        # Even if a malformed upstream payload claims 'green', any error finding forces 'red'.
        session = _DummySession(
            _DummyResponse(
                200,
                b'{"traffic_light":"green","format":"xrechnung-cii","violations":[{"rule":"BR-DE-15","severity":"error","field":"BT-10","message":"Missing BT-10","doc_url":"https://erechnungsampel.de/regeln/br-de-15"}]}',
                headers={"X-Request-Id": "req-test-1"},
            )
        )
        client = api_client.ERechnungsAmpelClient("era_live_test", session=session)
        report = client.validate_invoice(b'<?xml version="1.0"?><Invoice/>', filename="test.xml")
        self.assertEqual(report["traffic_light"], "red")
        self.assertEqual(report["error_count"], 1)
        self.assertEqual(report["request_id"], "req-test-1")
        self.assertEqual(report["violations"][0]["doc_url"], "https://erechnungsampel.de/regeln/br-de-15")

    def test_visualize_invoice_verifies_pdf_magic(self):
        session = _DummySession(
            _DummyResponse(
                200,
                b"%PDF-1.7\n%dummy",
                headers={"X-Erechnung-Traffic-Light": "green", "X-Request-Id": "req-pdf-1"},
            )
        )
        client = api_client.ERechnungsAmpelClient("era_live_test", session=session)
        res = client.visualize_invoice(b'<?xml version="1.0"?><Invoice/>', filename="RE-42.xml")
        self.assertEqual(res["filename"], "RE-42_readable.pdf")
        self.assertEqual(res["traffic_light"], "green")
        self.assertTrue(res["pdf_bytes"].startswith(b"%PDF-"))

        bad_session = _DummySession(_DummyResponse(200, b"<html>not pdf</html>"))
        bad_client = api_client.ERechnungsAmpelClient("era_live_test", session=bad_session)
        with self.assertRaises(api_client.ERechnungsAmpelError) as ctx:
            bad_client.visualize_invoice(b'<?xml version="1.0"?><Invoice/>', filename="RE-42.xml")
        self.assertEqual(ctx.exception.code, "invalid_pdf")

    def test_extract_checks_summary_and_vies_header(self):
        checks = api_client.extract_checks_summary(
            {
                "iban": {"iban": "DE02120300000000202051", "country": "DE", "status": "valid"},
                "vat_ids": [
                    {"role": "seller", "vat_id": "DE123456789", "status": "valid"},
                    {"role": "buyer", "vat_id": "DE987654321", "status": "invalid"},
                ],
                "visual": {
                    "status": "mismatch",
                    "fields": [{"field": "total", "bt": "BT-112", "status": "mismatch"}],
                },
            }
        )
        self.assertEqual(checks["iban_status"], "valid")
        self.assertIn("DE02…2051", checks["iban_summary"])
        self.assertEqual(checks["vies_status"], "invalid")
        self.assertIn("seller: DE123456789 (valid)", checks["vies_summary"])
        self.assertIn("buyer: DE987654321 (invalid)", checks["vies_summary"])
        self.assertEqual(checks["visual_status"], "mismatch")
        self.assertIn("BT-112", checks["visual_summary"])

        session = _DummySession(
            _DummyResponse(200, b'{"traffic_light":"green","violations":[]}')
        )
        client = api_client.ERechnungsAmpelClient("era_live_test", session=session)
        client.validate_invoice(b'<?xml version="1.0"?><Invoice/>', check_vies=True)
        _, url, headers, _, _ = session.last_call
        self.assertIn("check_vies=true", url)
        self.assertEqual(headers.get("X-Erechnung-Check-Vies"), "1")

    def test_normalize_inbox_email(self):
        self.assertEqual(
            api_client.normalize_inbox_email("  Demo@Eingang.eRechnungsAmpel.de "),
            "demo@eingang.erechnungsampel.de",
        )
        self.assertEqual(api_client.normalize_inbox_email(""), "")
        with self.assertRaises(api_client.ERechnungsAmpelError):
            api_client.normalize_inbox_email("not-valid-email")


if __name__ == "__main__":
    unittest.main()
