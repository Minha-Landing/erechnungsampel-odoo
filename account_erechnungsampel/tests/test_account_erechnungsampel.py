# -*- coding: utf-8 -*-
import base64
from unittest.mock import patch

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.exceptions import UserError
from odoo.tests import tagged

from ..services.api_client import ERechnungsAmpelError


SAMPLE_XML = b'<?xml version="1.0" encoding="UTF-8"?><rsm:CrossIndustryInvoice/>'
SAMPLE_PDF = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF\n"


@tagged("post_install", "-at_install", "account_erechnungsampel")
class TestAccountERechnungsAmpel(AccountTestInvoicingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.icp = cls.env["ir.config_parameter"].sudo()
        cls.icp.set_param("account_erechnungsampel.api_key", "era_live_test_key_0001")
        cls.icp.set_param("account_erechnungsampel.language", "de")
        cls.icp.set_param("account_erechnungsampel.check_vies", "True")
        cls.icp.set_param("account_erechnungsampel.auto_validate_on_post", "False")
        cls.icp.set_param("account_erechnungsampel.inbox_email", "demo@eingang.erechnungsampel.de")

    def _create_invoice_with_xml(self, name="xrechnung.xml"):
        move = self.init_invoice("out_invoice", products=self.product_a)
        att = self.env["ir.attachment"].create(
            {
                "name": name,
                "type": "binary",
                "datas": base64.b64encode(SAMPLE_XML),
                "mimetype": "application/xml",
                "res_model": "account.move",
                "res_id": move.id,
            }
        )
        return move, att

    def test_01_settings_test_connection_and_validation(self):
        settings = self.env["res.config.settings"].create(
            {
                "erechnungsampel_api_key": "era_live_test_key_0001",
                "erechnungsampel_base_url": "https://api.erechnungsampel.de",
                "erechnungsampel_inbox_email": "valid@eingang.erechnungsampel.de",
                "erechnungsampel_check_vies": True,
            }
        )
        settings.execute()

        for plan, credits in (("free", 50), ("free", 15), ("free", 0), ("starter", 500), ("pro", 3000)):
            with self.subTest(plan=plan, credits=credits), patch(
                "odoo.addons.account_erechnungsampel.services.api_client.ERechnungsAmpelClient.get_account",
                return_value={"plan": plan, "credits": credits, "tariffs": {"validate": 1, "visualize": 1}},
            ):
                action = settings.action_erechnungsampel_test_connection()
                self.assertEqual(action["tag"], "display_notification")
                self.assertEqual(action["params"]["type"], "success")
                self.assertIn(plan.capitalize(), action["params"]["message"])
                self.assertIn("%s credits" % credits, action["params"]["message"])

        bad_inbox = self.env["res.config.settings"].create(
            {"erechnungsampel_inbox_email": "not-an-email"}
        )
        with self.assertRaises(UserError):
            bad_inbox.execute()

        bad_url = self.env["res.config.settings"].create(
            {"erechnungsampel_base_url": "http://insecure.example"}
        )
        with self.assertRaises(UserError):
            bad_url.execute()

    def test_02_validate_green_persists_4_layer_checks_and_copy_resets(self):
        move, _att = self._create_invoice_with_xml("xrechnung-01.xml")
        mock_report = {
            "traffic_light": "green",
            "format": "xrechnung-cii",
            "profile": "XRECHNUNG",
            "rules_version": "XRechnung 3.0.2 / configuration 2026-08-31",
            "duration_ms": 24,
            "request_id": "req-odoo-green",
            "error_count": 0,
            "warning_count": 0,
            "violations": [],
            "invoice": {"number": "RE-100"},
            "checks": {
                "iban_status": "valid",
                "iban_summary": "valid (DE02…2051)",
                "vies_status": "valid",
                "vies_summary": "seller: DE123456789 (valid)",
                "visual_status": "match",
                "visual_summary": "match",
            },
        }
        with patch(
            "odoo.addons.account_erechnungsampel.services.api_client.ERechnungsAmpelClient.validate_invoice",
            return_value=mock_report,
        ) as mock_val:
            action = move.action_erechnungsampel_validate()

        mock_val.assert_called_once()
        self.assertTrue(mock_val.call_args.kwargs.get("check_vies"))
        self.assertEqual(action["params"]["type"], "success")
        self.assertEqual(move.erechnungsampel_status, "green")
        self.assertEqual(move.erechnungsampel_iban_check, "valid (DE02…2051)")
        self.assertEqual(move.erechnungsampel_vies_check, "seller: DE123456789 (valid)")
        self.assertEqual(move.erechnungsampel_visual_check, "match")

        # Edge case: duplicating a validated invoice MUST NOT carry over the Green badge!
        copied = move.copy()
        self.assertEqual(copied.erechnungsampel_status, "none")
        self.assertFalse(copied.erechnungsampel_finding_ids)
        self.assertFalse(copied.erechnungsampel_iban_check)

    def test_03_validate_red_persists_findings_and_visualize_pdf(self):
        move, _att = self._create_invoice_with_xml("broken.xml")
        mock_red = {
            "traffic_light": "red",
            "format": "xrechnung-cii",
            "profile": "XRECHNUNG",
            "rules_version": "XRechnung 3.0.2",
            "duration_ms": 19,
            "request_id": "req-odoo-red",
            "error_count": 1,
            "warning_count": 0,
            "violations": [
                {
                    "rule": "BR-DE-15",
                    "severity": "error",
                    "field": "BT-10",
                    "message": "Missing buyer reference",
                    "doc_url": "https://erechnungsampel.de/regeln/br-de-15",
                }
            ],
            "invoice": {},
            "checks": {},
        }
        with patch(
            "odoo.addons.account_erechnungsampel.services.api_client.ERechnungsAmpelClient.validate_invoice",
            return_value=mock_red,
        ):
            action = move.action_erechnungsampel_validate()

        self.assertEqual(action["params"]["type"], "danger")
        self.assertEqual(move.erechnungsampel_status, "red")
        self.assertEqual(len(move.erechnungsampel_finding_ids), 1)
        self.assertEqual(move.erechnungsampel_finding_ids[0].rule, "BR-DE-15")

        with patch(
            "odoo.addons.account_erechnungsampel.services.api_client.ERechnungsAmpelClient.visualize_invoice",
            return_value={
                "pdf_bytes": SAMPLE_PDF,
                "filename": "broken_readable.pdf",
                "traffic_light": "red",
                "format": "xrechnung-cii",
                "profile": "XRECHNUNG",
                "request_id": "req-pdf",
            },
        ):
            url_action = move.action_erechnungsampel_visualize_pdf()
        self.assertEqual(url_action["type"], "ir.actions.act_url")
        self.assertIn("/web/content/", url_action["url"])

    def test_04_bulk_validate_skips_already_valid_and_send_to_inbox(self):
        m1, _att1 = self._create_invoice_with_xml("m1.xml")
        m2, att2 = self._create_invoice_with_xml("m2.xml")
        m1.write({"erechnungsampel_status": "green"})

        mock_green = {
            "traffic_light": "green",
            "format": "xrechnung-cii",
            "profile": "XRECHNUNG",
            "rules_version": "XRechnung 3.0.2",
            "duration_ms": 15,
            "request_id": "req-bulk",
            "error_count": 0,
            "warning_count": 0,
            "violations": [],
            "invoice": {},
            "checks": {},
        }
        with patch(
            "odoo.addons.account_erechnungsampel.services.api_client.ERechnungsAmpelClient.validate_invoice",
            return_value=mock_green,
        ) as mock_val:
            res = (m1 | m2).action_erechnungsampel_bulk_validate()

        # m1 already green -> skipped; only m2 called!
        self.assertEqual(mock_val.call_count, 1)
        self.assertEqual(m2.erechnungsampel_status, "green")
        self.assertIn("1 valid", res["params"]["message"])
        self.assertIn("1 skipped", res["params"]["message"])

        # Send m2 to configured Inbox address (mock SMTP send; verify attachment & fail-loud)
        with patch("odoo.addons.mail.models.mail_mail.MailMail.send") as mock_send:
            inbox_res = m2.action_erechnungsampel_send_to_inbox()
        mock_send.assert_called_once()
        self.assertEqual(inbox_res["params"]["type"], "success")
        self.assertIn("demo@eingang.erechnungsampel.de", inbox_res["params"]["message"])
        # Original invoice XML attachment must remain intact!
        self.assertTrue(att2.exists())

    def test_05_standalone_validator_wizard(self):
        wiz = self.env["erechnungsampel.validate.wizard"].create(
            {
                "file_name": "test.xml",
                "file_data": base64.b64encode(SAMPLE_XML),
                "check_vies": True,
            }
        )
        mock_green = {
            "traffic_light": "green",
            "format": "xrechnung-cii",
            "profile": "XRECHNUNG",
            "rules_version": "XRechnung 3.0.2",
            "duration_ms": 20,
            "request_id": "req-wiz",
            "error_count": 0,
            "warning_count": 0,
            "violations": [],
            "invoice": {
                "number": "RE-2026-0101",
                "issue_date": "2026-11-18",
                "currency": "EUR",
                "seller": {"name": "Muster Software GmbH"},
                "buyer": {"name": "Beispiel Handel AG"},
                "totals": {"gross": "1642.20"},
            },
            "checks": {
                "iban_status": "valid",
                "iban_summary": "valid (DE02…2051)",
                "vies_status": "valid",
                "vies_summary": "seller: DE123456789 (valid)",
                "visual_status": "",
                "visual_summary": "",
            },
        }
        with patch(
            "odoo.addons.account_erechnungsampel.services.api_client.ERechnungsAmpelClient.validate_invoice",
            return_value=mock_green,
        ):
            wiz.action_validate()
        self.assertEqual(wiz.status, "green")
        self.assertEqual(wiz.invoice_number, "RE-2026-0101")
        self.assertEqual(wiz.seller_name, "Muster Software GmbH")
        self.assertEqual(wiz.gross_total, "1642.20 EUR")
        self.assertEqual(wiz.iban_check, "valid (DE02…2051)")
        self.assertEqual(wiz.vies_check, "seller: DE123456789 (valid)")

    def test_06_opt_in_auto_validate_on_post_is_non_blocking(self):
        self.icp.set_param("account_erechnungsampel.auto_validate_on_post", "True")
        try:
            m_ok, _att_ok = self._create_invoice_with_xml("post-ok.xml")
            mock_green = {
                "traffic_light": "green",
                "format": "xrechnung-cii",
                "profile": "XRECHNUNG",
                "rules_version": "XRechnung 3.0.2",
                "duration_ms": 14,
                "request_id": "req-post-ok",
                "error_count": 0,
                "warning_count": 0,
                "violations": [],
                "invoice": {},
                "checks": {},
            }
            with patch(
                "odoo.addons.account_erechnungsampel.services.api_client.ERechnungsAmpelClient.validate_invoice",
                return_value=mock_green,
            ):
                m_ok.action_post()
            self.assertEqual(m_ok.state, "posted")
            self.assertEqual(m_ok.erechnungsampel_status, "green")

            # Edge case: transient API error MUST NOT block posting the accounting entry!
            m_err, _att_err = self._create_invoice_with_xml("post-err.xml")
            with patch(
                "odoo.addons.account_erechnungsampel.services.api_client.ERechnungsAmpelClient.validate_invoice",
                side_effect=ERechnungsAmpelError("API timeout", status_code=504, code="network_error"),
            ):
                m_err.action_post()
            self.assertEqual(m_err.state, "posted")
            self.assertIn("API timeout", m_err.erechnungsampel_last_error or "")
        finally:
            self.icp.set_param("account_erechnungsampel.auto_validate_on_post", "False")

    def test_07_bulk_reports_all_pending_after_credit_or_key_refusal(self):
        # Um lote pode ter vinte faturas mesmo se a cota for quinze.
        invoices = self.env["account.move"]
        for i in range(20):
            invoices |= self.init_invoice("out_invoice", products=self.product_a)
        invoices[-1].write({"erechnungsampel_status": "green"})
        for status, successful, reason in ((402, 15, "not enough credits"), (401, 0, "key was rejected")):
            replies = [{"traffic_light": "green"}] * successful + [
                ERechnungsAmpelError("Test failure", status_code=status)
            ]
            with self.subTest(status=status), patch.object(
                type(invoices), "_erechnungsampel_validate_single", side_effect=replies,
            ) as validate:
                result = invoices.action_erechnungsampel_bulk_validate()["params"]
                self.assertEqual(validate.call_count, successful + 1)
                self.assertTrue(result["sticky"])
                self.assertEqual(result["type"], "warning")
                self.assertIn(reason, result["message"])
                self.assertIn("0 failed", result["message"])
                self.assertIn("1 already valid", result["message"])
                self.assertIn("%d pending" % (19 - successful), result["message"])
                self.assertNotIn("validation complete", result["message"])

    def test_08_account_balance_in_german_even_for_english_reports(self):
        self.env["res.lang"]._activate_lang("de_DE")
        settings = self.env["res.config.settings"].with_context(lang="de_DE").create(
            {"erechnungsampel_language": "en"}
        )
        with patch(
            "odoo.addons.account_erechnungsampel.services.api_client.ERechnungsAmpelClient.get_account",
            return_value={"plan": "free", "credits": 15},
        ):
            result = settings.action_erechnungsampel_test_connection()
        self.assertEqual(result["params"]["title"], "Mit eRechnungsAmpel verbunden")
        self.assertIn("Guthaben: 15 Credits", result["params"]["message"])
