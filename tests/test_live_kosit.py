# -*- coding: utf-8 -*-
"""
Optional live integration test against https://api.erechnungsampel.de.
Requires ERA_API_KEY env var (skipped cleanly when unset).
"""

import importlib.util
import os
import pathlib
import unittest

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

GREEN_XML = pathlib.Path(
    "/home/nellys/projetos/erechnungsampel/.local/auditoria-validacao-2026-11-29/01-b2b-padrao-cii.xml"
)
RED_XML = pathlib.Path(
    "/home/nellys/projetos/erechnungsampel/site/public/beispiel/xrechnung-ohne-kaeuferreferenz.xml"
)


@unittest.skipUnless(os.environ.get("ERA_API_KEY"), "Set ERA_API_KEY to run live KoSIT checks")
class TestLiveKoSIT(unittest.TestCase):
    def setUp(self):
        self.client = api_client.ERechnungsAmpelClient(
            api_key=os.environ["ERA_API_KEY"],
            language="de",
        )

    def test_01_get_account_zero_credits(self):
        account = self.client.get_account()
        self.assertIn(account.get("plan"), ("free", "starter", "pro"))
        self.assertIsInstance(account.get("credits"), int)

    def test_02_validate_green_and_red_live(self):
        if GREEN_XML.exists():
            green = self.client.validate_invoice(
                GREEN_XML.read_bytes(),
                filename=GREEN_XML.name,
                check_vies=True,
            )
            self.assertEqual(green["traffic_light"], "green")
            self.assertEqual(green["error_count"], 0)
            summary = api_client.extract_invoice_summary(green["invoice"])
            self.assertEqual(summary["number"], "RE-2026-0101")
            self.assertEqual(summary["seller_name"], "Muster Software GmbH")
            self.assertEqual(summary["gross_total"], "1642.20 EUR")
            # 4-layer checks: IBAN + VAT ID / VIES returned by live production API!
            self.assertEqual(green["checks"]["iban_status"], "valid")
            self.assertTrue(green["checks"]["vies_summary"])

        if RED_XML.exists():
            red = self.client.validate_invoice(RED_XML.read_bytes(), filename=RED_XML.name)
            self.assertEqual(red["traffic_light"], "red")
            self.assertGreaterEqual(red["error_count"], 1)
            rules = [v["rule"] for v in red["violations"]]
            self.assertIn("BR-DE-15", rules)

    def test_03_visualize_readable_pdf_live(self):
        if GREEN_XML.exists():
            res = self.client.visualize_invoice(GREEN_XML.read_bytes(), filename=GREEN_XML.name)
            self.assertTrue(res["pdf_bytes"].startswith(b"%PDF-"))
            self.assertGreater(len(res["pdf_bytes"]), 5000)
            self.assertEqual(res["traffic_light"], "green")


if __name__ == "__main__":
    unittest.main()
