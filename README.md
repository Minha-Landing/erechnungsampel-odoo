# eRechnungsAmpel — XRechnung & ZUGFeRD KoSIT Validator for Odoo

Free open-source Odoo module (`account_erechnungsampel`) for validating German EN 16931 e-invoices (**XRechnung 3.0.2** UBL/CII XML and **ZUGFeRD / Factur-X** PDF/A-3) against the official **KoSIT validator** via [eRechnungsAmpel](https://erechnungsampel.de).

Compatible with **Odoo 19.0**, **Odoo 18.0**, and **Odoo 17.0** (Community & Enterprise — branches `19.0`, `18.0`, `17.0`).

## Features

- **Included from the Free Plan:** Create a free API key at [erechnungsampel.de/dashboard/keys](https://erechnungsampel.de/dashboard/keys) (**50 checks/month, up to 2 active keys — no credit card required**), scaling to **Starter** (500 credits/month) and **Pro** (3,000 credits/month).
- **Direct Invoice & Vendor Bill Validation (`account.move`):** Works with Odoo's native `account_edi_ubl_cii` XRechnung / ZUGFeRD attachments as well as manually attached incoming supplier XML/PDF bills.
- **Fail-Loud Traffic Light & Rule Guide Links:** Displays `Green` / `Yellow` / `Red` status in the invoice form, list view, and search filters, with structured `BR-*` / `BR-DE-*` findings and direct fix-guide links. An invoice rejected by KoSIT is never marked valid.
- **One-Click Readable PDF Rendering:** Renders any XRechnung XML or ZUGFeRD PDF into a formatted German or English readable PDF via `POST /v1/visualize` and attaches it directly to the invoice.
- **Bulk Validation Action:** Validate up to 20 selected invoices at once from the Invoices/Bills list (skipping already valid invoices and stopping early on `401`/`402`).
- **Standalone Validator Wizard (`Accounting → Reporting → eRechnungsAmpel Validator`):** Upload any incoming or outgoing XML/PDF to run an ad-hoc KoSIT check or render a readable PDF.
- **Privacy & Scope:** Files are only sent to `api.erechnungsampel.de` (Frankfurt, Germany) when explicitly triggered, are never logged, and are deleted within 30 minutes. Format validation only — no tax advice and no GoBD archiving service.

## Installation

1. Install via the **Odoo Apps Store** (search *XRechnung KoSIT Validator*) or clone the matching branch (`19.0`, `18.0`, or `17.0`) into your Odoo `addons_path`.
2. Update Apps List and install **XRechnung KoSIT Validator** (`account_erechnungsampel`).
3. Open **Accounting → Configuration → Settings → eRechnungsAmpel**, enter your API key (`era_live_...`), and click **Test Connection (0 credits)**.

## Development & Tests

```bash
python3 -m unittest discover -s tests -v
```

Optional live KoSIT check (reads API key from `ERA_API_KEY`, never printed):

```bash
ERA_API_KEY=... python3 -m unittest tests/test_live_kosit.py -v
```

## License

LGPL-3.0 — see [LICENSE](LICENSE).
