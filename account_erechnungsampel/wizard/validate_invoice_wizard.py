# -*- coding: utf-8 -*-
import base64

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from ..services.api_client import (
    DEFAULT_BASE_URL,
    ERechnungsAmpelClient,
    ERechnungsAmpelError,
    extract_invoice_summary,
)


class ERechnungsAmpelValidateWizardFinding(models.TransientModel):
    _name = "erechnungsampel.validate.wizard.finding"
    _description = "Standalone KoSIT Validator Finding"
    _order = "severity asc, id asc"

    wizard_id = fields.Many2one(
        comodel_name="erechnungsampel.validate.wizard",
        required=True,
        ondelete="cascade",
    )
    rule = fields.Char(string="Rule", readonly=True)
    severity = fields.Selection(
        selection=[("error", "Error"), ("warning", "Warning")],
        string="Severity",
        readonly=True,
    )
    field_path = fields.Char(string="Field", readonly=True)
    message = fields.Text(string="Details", readonly=True)
    doc_url = fields.Char(string="Rule Guide", readonly=True)


class ERechnungsAmpelValidateWizard(models.TransientModel):
    _name = "erechnungsampel.validate.wizard"
    _description = "eRechnungsAmpel Standalone KoSIT Validator & PDF Renderer"

    @api.model
    def _default_check_vies(self):
        val = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("account_erechnungsampel.check_vies", "False")
        )
        return str(val or "").strip().lower() in ("1", "true", "yes", "on")

    file_data = fields.Binary(
        string="E-Invoice File (XML or PDF)",
        attachment=False,
        help="Upload an XRechnung XML (UBL/CII) or ZUGFeRD / Factur-X PDF file (max. 10 MiB).",
    )
    file_name = fields.Char(string="Filename")
    check_vies = fields.Boolean(
        string="Check EU VAT ID live via VIES",
        default=_default_check_vies,
        help="Opt-in: additionally verify seller and buyer EU VAT IDs live against the EU VIES registry.",
    )

    status = fields.Selection(
        selection=[
            ("none", "Not validated"),
            ("green", "Green — Passed official KoSIT validation"),
            ("yellow", "Yellow — Valid with warnings"),
            ("red", "Red — Failed official KoSIT validation"),
        ],
        string="Validation Result",
        default="none",
        readonly=True,
    )
    detected_format = fields.Char(string="Format", readonly=True)
    detected_profile = fields.Char(string="Profile", readonly=True)
    rules_version = fields.Char(string="KoSIT Ruleset", readonly=True)
    duration_ms = fields.Integer(string="Duration (ms)", readonly=True)
    request_id = fields.Char(string="Request ID", readonly=True)

    iban_check = fields.Char(string="IBAN Check (Mod-97)", readonly=True)
    vies_check = fields.Char(string="EU VAT ID / VIES Check", readonly=True)
    visual_check = fields.Char(string="ZUGFeRD Visual Check", readonly=True)

    invoice_number = fields.Char(string="Invoice Number", readonly=True)
    issue_date = fields.Char(string="Issue Date", readonly=True)
    seller_name = fields.Char(string="Seller", readonly=True)
    buyer_name = fields.Char(string="Buyer", readonly=True)
    gross_total = fields.Char(string="Gross Total", readonly=True)

    error_count = fields.Integer(string="Errors", readonly=True)
    warning_count = fields.Integer(string="Warnings", readonly=True)
    finding_ids = fields.One2many(
        comodel_name="erechnungsampel.validate.wizard.finding",
        inverse_name="wizard_id",
        string="Findings",
        readonly=True,
    )

    def _get_client(self):
        if not self.env.user.has_group("account.group_account_invoice"):
            raise AccessError(
                _("You need Accounting / Invoicing permissions to use the eRechnungsAmpel validator.")
            )
        icp = self.env["ir.config_parameter"].sudo()
        return ERechnungsAmpelClient(
            api_key=(icp.get_param("account_erechnungsampel.api_key", "") or "").strip(),
            base_url=icp.get_param("account_erechnungsampel.base_url", DEFAULT_BASE_URL),
            language=icp.get_param("account_erechnungsampel.language", "de"),
        )

    def _read_uploaded_bytes(self):
        self.ensure_one()
        if not self.file_data:
            raise UserError(
                _("Please choose an XRechnung XML or ZUGFeRD / Factur-X PDF file first.")
            )
        return self.file_name or "invoice.xml", base64.b64decode(self.file_data)

    def action_validate(self):
        """Runs live official 4-layer KoSIT validation on the uploaded file."""
        self.ensure_one()
        client = self._get_client()
        filename, payload = self._read_uploaded_bytes()
        try:
            report = client.validate_invoice(
                payload,
                filename=filename,
                check_vies=bool(self.check_vies),
            )
        except ERechnungsAmpelError as exc:
            raise UserError(str(exc)) from exc

        summary = extract_invoice_summary(report.get("invoice"))
        checks = report.get("checks") or {}

        finding_cmds = [(5, 0, 0)]
        for item in report["violations"]:
            finding_cmds.append(
                (
                    0,
                    0,
                    {
                        "rule": item["rule"],
                        "severity": item["severity"],
                        "field_path": item["field"],
                        "message": item["message"],
                        "doc_url": item["doc_url"],
                    },
                )
            )

        self.write(
            {
                "status": report["traffic_light"],
                "detected_format": report["format"],
                "detected_profile": report["profile"],
                "rules_version": report["rules_version"],
                "duration_ms": report["duration_ms"],
                "request_id": report["request_id"],
                "iban_check": checks.get("iban_summary") or False,
                "vies_check": checks.get("vies_summary") or False,
                "visual_check": checks.get("visual_summary") or False,
                "invoice_number": summary["number"],
                "issue_date": summary["issue_date"],
                "seller_name": summary["seller_name"],
                "buyer_name": summary["buyer_name"],
                "gross_total": summary["gross_total"],
                "error_count": report["error_count"],
                "warning_count": report["warning_count"],
                "finding_ids": finding_cmds,
            }
        )

        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_download_pdf(self):
        """Renders the uploaded e-invoice as a readable German/English PDF."""
        self.ensure_one()
        client = self._get_client()
        filename, payload = self._read_uploaded_bytes()
        try:
            result = client.visualize_invoice(payload, filename=filename)
        except ERechnungsAmpelError as exc:
            raise UserError(str(exc)) from exc

        attachment = self.env["ir.attachment"].create(
            {
                "name": result["filename"],
                "type": "binary",
                "datas": base64.b64encode(result["pdf_bytes"]),
                "mimetype": "application/pdf",
                "res_model": self._name,
                "res_id": self.id,
            }
        )
        return {
            "type": "ir.actions.act_url",
            "url": f"/web/content/{attachment.id}?download=true",
            "target": "self",
        }
