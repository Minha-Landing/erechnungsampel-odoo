# -*- coding: utf-8 -*-
{
    "name": "XRechnung KoSIT Validator",
    "summary": "Official KoSIT validation (EN 16931 / XRechnung 3.0 / ZUGFeRD) and readable PDF rendering via eRechnungsAmpel",
    "description": """
Official KoSIT E-Invoice Validation & Readable PDF Rendering for Odoo Accounting.

Validate outgoing and incoming German e-invoices (XRechnung UBL/CII XML and ZUGFeRD / Factur-X PDF/A-3)
against the official KoSIT validator directly from Odoo invoices, vendor bills, and the standalone validator wizard.

Key features:
- Official KoSIT validation (EN 16931, XRechnung 3.0.2, ZUGFeRD / Factur-X) with Green / Yellow / Red traffic light
- Works out of the box with the free eRechnungsAmpel plan (50 checks/month, up to 2 active API keys, no credit card required)
- Structured BR-* and BR-DE-* rule findings with direct fix-guide links
- One-click human-readable PDF rendering attached directly to the invoice
- Bulk validation action for up to 20 invoices per run (skipping already valid invoices)
- Standalone XML/PDF Validator & Readable PDF Wizard under Accounting -> Reporting
- Strictly opt-in: files are only sent to api.erechnungsampel.de (Frankfurt, Germany) when triggered, never logged, and deleted within 30 minutes
- Format validation only — no tax advice and no GoBD archiving service
    """,
    "version": "18.0.1.0.0",
    "category": "Accounting/Localizations/EDI",
    "author": "Minha Landing (eRechnungsAmpel)",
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
