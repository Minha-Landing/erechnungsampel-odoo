# eRechnungsAmpel — XRechnung & ZUGFeRD 4-Layer KoSIT Validator for Odoo

Free open-source Odoo module (`account_erechnungsampel`) for validating German EN 16931 e-invoices (**XRechnung 3.0.2** UBL/CII XML and **ZUGFeRD / Factur-X** PDF/A-3) against the official **KoSIT validator** plus **SEPA IBAN**, live **EU VIES VAT ID**, **ZUGFeRD visual check**, **Readable PDF**, and **Email Inbox (Posteingang)** forwarding via [eRechnungsAmpel](https://erechnungsampel.de).

CI runs the official Odoo Community Docker images for **Odoo 19.0**, **18.0**, and **17.0** on the corresponding branches `19.0`, `18.0`, and `17.0`.

## 4-Layer Validation & Features

1. **Layer 1 — Official KoSIT & EN 16931 Validation:** Checks XRechnung 3.0.2 (UBL & CII) and ZUGFeRD / Factur-X against the official KoSIT ruleset (`BR-*`, `BR-DE-*`, `PEPPOL-*`). An invoice rejected by KoSIT is never marked valid.
2. **Layer 2 — SEPA IBAN Check (Mod-97):** Automatically verifies the IBAN checksum (BT-84) extracted from the e-invoice XML.
3. **Layer 3 — Live EU VIES VAT ID Check (USt-IdNr., opt-in):** Optionally checks seller and buyer EU VAT IDs live against the European Commission VIES registry (`?check_vies=true`). Only country code and VAT ID leave the server.
4. **Layer 4 — ZUGFeRD Visual Check (Sichtbild-Abgleich):** For hybrid ZUGFeRD / Factur-X PDFs, compares visible PDF values against the embedded XML data to detect discrepancies.
5. **One-Click Readable PDF (`POST /v1/visualize`):** Renders any XRechnung XML or ZUGFeRD PDF into a formatted German or English readable PDF and attaches it directly to the Odoo invoice.
6. **Email Inbox Forwarding (`Posteingang`):** Configure your personal `@eingang.erechnungsampel.de` address from [erechnungsampel.de/dashboard/inbox](https://erechnungsampel.de/dashboard/inbox) and forward Odoo invoices with one click for dashboard history. Starter and Pro can forward invoices to a confirmed accounting mailbox. A rule in that mailbox can send them on to DATEV.
7. **Opt-In Auto-Validate on Post & Bulk Action:** Optionally validate invoices automatically on post (never blocks accounting on network errors) or batch-validate up to 20 selected invoices at once (skipping already valid invoices).
8. **Standalone Validator Wizard (`Accounting → Reporting → eRechnungsAmpel Validator`):** Upload any incoming or outgoing XML/PDF for an ad-hoc 4-layer check or readable PDF download.

## 3-Step Setup

1. **Install the module:** Install **XRechnung KoSIT Validator** (`account_erechnungsampel`) from the Odoo Apps Store or clone branch `19.0`, `18.0`, or `17.0` into your `addons_path`.
2. **Create a free API key:** Sign up at [erechnungsampel.de/dashboard/keys](https://erechnungsampel.de/dashboard/keys). Free includes 1 active API key. No credit card is required.
3. **Connect in Odoo:** Open **Accounting → Configuration → Settings → eRechnungsAmpel**, paste your `era_live_...` API key, optionally enable **Live EU VIES** and enter your **Posteingang** email and save the settings. Then return to **eRechnungsAmpel** and click **Test Connection (0 credits)**.

## Plans (excl. VAT)

| Plan | Monthly Price | Validation & PDF Credits | Active API Keys | Email Inbox (Posteingang) |
|---|---|---|---|---|
| **Free** | 0 EUR / month | 15 / month | 1 key | Up to 10 invoices / month, counted against the 15 credits |
| **Starter** | 9 EUR / month (7.50 EUR per month billed annually) | 500 / month | Up to 5 keys | Included + accounting forwarding (0 extra credits) |
| **Pro** | 29 EUR / month (24.17 EUR per month billed annually) | 3,000 / month | Up to 20 keys | Up to 20 client mailboxes (*Mandanten-Postfächer*) |

Accounts created from 1 January 2027 at 00:00 UTC use these Free limits immediately. Earlier accounts keep 50 monthly credits and up to 2 active API keys until 1 February 2027 at 00:00 UTC. Each check or readable PDF uses 1 credit. The connection test is free.

On Free, if you have more than one key at the changeover, the key used for the most recently completed operation, including a trial conversion, remains active. If usage is tied or no key has been used, the newest key stays active. Other keys are paused. Check the [key status](https://erechnungsampel.de/dashboard/keys) and enter an active key in Odoo.

## Privacy & Legal Scope

- Files are only sent to `api.erechnungsampel.de` (server in Frankfurt, Germany) when explicitly triggered (or when opt-in Auto-Validate on Post is enabled).
- Files are never logged and are deleted within 30 minutes.
- Format validation only — no tax advice (`keine Steuerberatung`) and no GoBD archiving service.

## Development & Automated Tests

```bash
# Pure-Python unit tests (4-layer checks, VIES header/query, inbox validation, fail-loud errors)
python3 -m unittest discover -s tests -p "test_api_client.py" -v
```

Optional live production KoSIT + VIES check (reads key from `ERA_API_KEY`, never printed):

```bash
ERA_API_KEY=... python3 -m unittest tests/test_live_kosit.py -v
```

Real Odoo ORM tests (`account_erechnungsampel/tests/test_account_erechnungsampel.py`) run automatically in GitHub Actions against official `odoo:17.0`, `odoo:18.0`, and `odoo:19.0` Docker images with PostgreSQL 16.

## License

LGPL-3.0 — see [LICENSE](LICENSE).
