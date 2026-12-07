# -*- coding: utf-8 -*-
{
    "name": "XRechnung KoSIT Validator",
    "summary": "Official KoSIT validation (EN 16931 / XRechnung 3.0 / ZUGFeRD), EU VIES VAT & IBAN checks, readable PDF & Inbox forwarding",
    "description": """
Official 4-Layer German E-Invoice Validation (KoSIT, EU VIES, IBAN, ZUGFeRD Visual Check),
Readable PDF Rendering, and Email Inbox (Posteingang) Forwarding for Odoo Accounting.

Validate outgoing customer invoices and incoming vendor bills (XRechnung 3.0 UBL/CII XML and
ZUGFeRD / Factur-X PDF/A-3) against the official German KoSIT validator directly inside Odoo.

Key features:

- Layer 1 — Official KoSIT Validator (EN 16931, XRechnung 3.0.2, ZUGFeRD / Factur-X, German BR-DE-* rules)
- Layer 2 — SEPA IBAN Check (ISO 13616 format & ISO 7064 Mod-97-10 checksum)
- Layer 3 — EU VAT ID / USt-IdNr. Check (format + opt-in live European Commission VIES verification)
- Layer 4 — ZUGFeRD Visual PDF-vs-XML Consistency Check (Sichtbild-Abgleich)
- One-click Human-Readable PDF rendering attached directly to the invoice
- One-click forwarding to your eRechnungsAmpel Email Inbox (Posteingang) for history & Steuerberater/DATEV forwarding
- Bulk KoSIT validation action for up to 20 invoices per run + opt-in auto-validation on invoice post
- Standalone XML/PDF Validator & Readable PDF Wizard under Accounting -> Reporting
- Works out of the box from the Free plan (50 validation checks/month, 10 inbox checks/month, up to 2 active API keys, no credit card)
- Privacy & Scope: Strictly opt-in; processed in Frankfurt (Germany), deleted within 30 minutes, never logged. Format validation only — no tax advice and no GoBD archiving service.
    """,
    "version": "18.0.1.1.0",
    "category": "Accounting/Localizations/EDI",
    "author": "eRechnungsAmpel",
    "website": "https://erechnungsampel.de/en/docs",
    "license": "LGPL-3",
    "depends": [
        "account",
    ],
    "data": [
        "security/ir.model.access.csv",
        "views/res_config_settings_views.xml",
        "views/account_move_views.xml",
        "views/validate_invoice_wizard_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "account_erechnungsampel/static/src/scss/erechnungsampel.scss",
        ],
    },
    "images": [
        "static/description/banner.png",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}
