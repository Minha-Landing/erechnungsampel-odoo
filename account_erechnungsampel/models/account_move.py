# -*- coding: utf-8 -*-
import base64
import logging

from markupsafe import escape

from odoo import _, fields, models
from odoo.exceptions import AccessError, UserError

from ..services.api_client import (
    DEFAULT_BASE_URL,
    ERechnungsAmpelClient,
    ERechnungsAmpelError,
    normalize_inbox_email,
    select_best_einvoice_attachment,
)

_logger = logging.getLogger(__name__)

INVOICE_MOVE_TYPES = ("out_invoice", "out_refund", "in_invoice", "in_refund")
BULK_BATCH_LIMIT = 20


def _param_is_truthy(val) -> bool:
    return str(val or "").strip().lower() in ("1", "true", "yes", "on")


class AccountMove(models.Model):
    _inherit = "account.move"

    erechnungsampel_status = fields.Selection(
        selection=[
            ("none", "Not validated"),
            ("green", "Green (KoSIT Valid)"),
            ("yellow", "Yellow (Warnings)"),
            ("red", "Red (Errors)"),
        ],
        string="E-Invoice (KoSIT)",
        default="none",
        copy=False,
        readonly=True,
        index=True,
    )
    erechnungsampel_format = fields.Char(
        string="E-Invoice Format",
        copy=False,
        readonly=True,
    )
    erechnungsampel_profile = fields.Char(
        string="EN 16931 Profile",
        copy=False,
        readonly=True,
    )
    erechnungsampel_rules_version = fields.Char(
        string="KoSIT Ruleset",
        copy=False,
        readonly=True,
    )
    erechnungsampel_validated_at = fields.Datetime(
        string="Validated At",
        copy=False,
        readonly=True,
    )
    erechnungsampel_duration_ms = fields.Integer(
        string="Validation Duration (ms)",
        copy=False,
        readonly=True,
    )
    erechnungsampel_request_id = fields.Char(
        string="Request ID",
        copy=False,
        readonly=True,
    )
    erechnungsampel_filename = fields.Char(
        string="Validated File",
        copy=False,
        readonly=True,
    )
    erechnungsampel_error_count = fields.Integer(
        string="Errors",
        default=0,
        copy=False,
        readonly=True,
    )
    erechnungsampel_warning_count = fields.Integer(
        string="Warnings",
        default=0,
        copy=False,
        readonly=True,
    )
    erechnungsampel_iban_check = fields.Char(
        string="IBAN Check (Mod-97)",
        copy=False,
        readonly=True,
    )
    erechnungsampel_vies_check = fields.Char(
        string="EU VAT ID / VIES Check",
        copy=False,
        readonly=True,
    )
    erechnungsampel_visual_check = fields.Char(
        string="ZUGFeRD Visual Check (PDF vs. XML)",
        copy=False,
        readonly=True,
    )
    erechnungsampel_last_error = fields.Text(
        string="Last Validation Notice",
        copy=False,
        readonly=True,
    )
    erechnungsampel_finding_ids = fields.One2many(
        comodel_name="erechnungsampel.finding",
        inverse_name="move_id",
        string="KoSIT Findings",
        copy=False,
        readonly=True,
    )

    def _erechnungsampel_check_access(self):
        if not self.env.user.has_group("account.group_account_invoice"):
            raise AccessError(
                _("You need Accounting / Invoicing permissions to validate e-invoices.")
            )

    def _erechnungsampel_get_client(self):
        icp = self.env["ir.config_parameter"].sudo()
        api_key = (icp.get_param("account_erechnungsampel.api_key", "") or "").strip()
        base_url = icp.get_param("account_erechnungsampel.base_url", DEFAULT_BASE_URL)
        language = icp.get_param("account_erechnungsampel.language", "de")
        return ERechnungsAmpelClient(
            api_key=api_key,
            base_url=base_url,
            language=language,
        )

    def _erechnungsampel_want_vies(self) -> bool:
        val = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("account_erechnungsampel.check_vies", "False")
        )
        return _param_is_truthy(val)

    def _erechnungsampel_find_attachment(self):
        """Locates the best XML or ZUGFeRD/Factur-X PDF attachment on this move."""
        self.ensure_one()
        candidates = []
        seen_ids = set()

        # 1. Native Odoo EDI XML (when account_edi_ubl_cii is installed).
        ubl_att = getattr(self, "ubl_cii_xml_id", False)
        if ubl_att and ubl_att.id not in seen_ids:
            seen_ids.add(ubl_att.id)
            candidates.append(
                {
                    "id": ubl_att.id,
                    "name": ubl_att.name or "",
                    "mimetype": ubl_att.mimetype or "",
                    "priority": 100,
                    "record": ubl_att,
                }
            )

        # 2. Native Odoo Invoice PDF (may embed ZUGFeRD / Factur-X XML).
        pdf_att = getattr(self, "invoice_pdf_report_id", False)
        if pdf_att and pdf_att.id not in seen_ids:
            seen_ids.add(pdf_att.id)
            candidates.append(
                {
                    "id": pdf_att.id,
                    "name": pdf_att.name or "",
                    "mimetype": pdf_att.mimetype or "",
                    "priority": 50,
                    "record": pdf_att,
                }
            )

        # 3. Any other XML/PDF attachments on this invoice (e.g. incoming vendor bills).
        attachments = self.env["ir.attachment"].search(
            [
                ("res_model", "=", "account.move"),
                ("res_id", "=", self.id),
                ("type", "=", "binary"),
            ],
            order="id desc",
        )
        for att in attachments:
            if att.id in seen_ids:
                continue
            seen_ids.add(att.id)
            candidates.append(
                {
                    "id": att.id,
                    "name": att.name or "",
                    "mimetype": att.mimetype or "",
                    "priority": 0,
                    "record": att,
                }
            )

        best = select_best_einvoice_attachment(candidates)
        return best["record"] if best else self.env["ir.attachment"]

    def _erechnungsampel_read_attachment_bytes(self):
        self.ensure_one()
        attachment = self._erechnungsampel_find_attachment()
        if not attachment:
            raise ERechnungsAmpelError(
                _(
                    "No XRechnung XML or ZUGFeRD / Factur-X PDF attachment found on invoice %(name)s. "
                    "Attach the e-invoice file or generate the EDI document first (0 credits consumed).",
                    name=self.name or str(self.id),
                ),
                code="no_attachment",
            )
        raw = attachment.raw
        if not raw and attachment.datas:
            raw = base64.b64decode(attachment.datas)
        return attachment.name or f"invoice_{self.id}.xml", bytes(raw or b"")

    def _erechnungsampel_validate_single(self, client, check_vies=None):
        """Runs 4-layer KoSIT validation for a single move and persists results & findings."""
        self.ensure_one()
        filename, payload = self._erechnungsampel_read_attachment_bytes()
        want_vies = self._erechnungsampel_want_vies() if check_vies is None else bool(check_vies)
        report = client.validate_invoice(payload, filename=filename, check_vies=want_vies)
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
                "erechnungsampel_status": report["traffic_light"],
                "erechnungsampel_format": report["format"],
                "erechnungsampel_profile": report["profile"],
                "erechnungsampel_rules_version": report["rules_version"],
                "erechnungsampel_validated_at": fields.Datetime.now(),
                "erechnungsampel_duration_ms": report["duration_ms"],
                "erechnungsampel_request_id": report["request_id"],
                "erechnungsampel_filename": filename,
                "erechnungsampel_error_count": report["error_count"],
                "erechnungsampel_warning_count": report["warning_count"],
                "erechnungsampel_iban_check": checks.get("iban_summary") or False,
                "erechnungsampel_vies_check": checks.get("vies_summary") or False,
                "erechnungsampel_visual_check": checks.get("visual_summary") or False,
                "erechnungsampel_last_error": False,
                "erechnungsampel_finding_ids": finding_cmds,
            }
        )

        post_chatter = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("account_erechnungsampel.post_chatter", "True")
        )
        if str(post_chatter).lower() not in ("false", "0", ""):
            light = report["traffic_light"]
            rules_ver = report["rules_version"] or "KoSIT"
            if light == "green":
                note = _(
                    "eRechnungsAmpel: Passed official KoSIT validation (GREEN · %(file)s · %(rules)s).",
                    file=filename,
                    rules=rules_ver,
                )
            elif light == "yellow":
                note = _(
                    "eRechnungsAmpel: Valid with %(warn)d warning(s) (YELLOW · %(file)s · %(rules)s).",
                    warn=report["warning_count"],
                    file=filename,
                    rules=rules_ver,
                )
            else:
                note = _(
                    "eRechnungsAmpel: Official KoSIT validation FAILED (RED · %(err)d error(s) · %(file)s). "
                    "Inspect the eRechnungsAmpel (KoSIT) tab for rule details.",
                    err=report["error_count"],
                    file=filename,
                )
            self.message_post(body=escape(note))

        return report

    def action_post(self):
        """Opt-in non-blocking KoSIT validation on post when enabled in Settings."""
        res = super().action_post()
        icp = self.env["ir.config_parameter"].sudo()
        if not _param_is_truthy(icp.get_param("account_erechnungsampel.auto_validate_on_post", "False")):
            return res

        client = self._erechnungsampel_get_client()
        if not client.api_key:
            return res

        for move in self.filtered(lambda m: m.move_type in INVOICE_MOVE_TYPES):
            if move.erechnungsampel_status in ("green", "yellow"):
                continue
            if not move._erechnungsampel_find_attachment():
                continue
            try:
                move._erechnungsampel_validate_single(client)
            except ERechnungsAmpelError as exc:
                # Never block posting accounting entries due to a transient API error.
                _logger.warning(
                    "eRechnungsAmpel auto-validate skipped for move %s: %s",
                    move.id,
                    exc.code or "error",
                )
                move.write({"erechnungsampel_last_error": str(exc)})
                if exc.status_code in (401, 402):
                    break
        return res

    def action_erechnungsampel_validate(self):
        """Validates the attached e-invoice against the official KoSIT validator."""
        self._erechnungsampel_check_access()
        self.ensure_one()
        if self.move_type not in INVOICE_MOVE_TYPES:
            raise UserError(
                _("KoSIT validation is available for customer invoices, vendor bills, and credit notes.")
            )

        client = self._erechnungsampel_get_client()
        try:
            report = self._erechnungsampel_validate_single(client)
        except ERechnungsAmpelError as exc:
            self.write({"erechnungsampel_last_error": str(exc)})
            raise UserError(str(exc)) from exc

        light = report["traffic_light"]
        notif_type = "success" if light == "green" else ("warning" if light == "yellow" else "danger")
        if light == "green":
            msg = _("Green — Passed official KoSIT validation with 0 errors.")
        elif light == "yellow":
            msg = _(
                "Yellow — Valid with %(count)d warning(s). Check the eRechnungsAmpel (KoSIT) tab.",
                count=report["warning_count"],
            )
        else:
            msg = _(
                "Red — Failed official KoSIT validation (%(count)d error(s)). "
                "Check the eRechnungsAmpel (KoSIT) tab for rule details.",
                count=report["error_count"],
            )

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("eRechnungsAmpel KoSIT Check"),
                "message": msg,
                "type": notif_type,
                "sticky": light == "red",
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    def action_erechnungsampel_bulk_validate(self):
        """Batch-validates up to 20 selected invoices, skipping already valid ones."""
        self._erechnungsampel_check_access()
        invoices = self.filtered(lambda m: m.move_type in INVOICE_MOVE_TYPES)
        if not invoices:
            raise UserError(_("Select at least one invoice, vendor bill, or credit note."))

        client = self._erechnungsampel_get_client()
        if not client.api_key:
            raise UserError(
                _(
                    "No eRechnungsAmpel API key configured. Enter an active key in "
                    "Accounting → Configuration → Settings → eRechnungsAmpel."
                )
            )

        batch = invoices[:BULK_BATCH_LIMIT]
        capped = max(0, len(invoices) - len(batch))
        ok_count = 0
        fail_count = 0
        unchecked = batch.filtered(lambda m: m.erechnungsampel_status not in ("green", "yellow"))
        skip_count = len(batch) - len(unchecked)
        stop_reason = ""

        for move in unchecked:
            try:
                report = move._erechnungsampel_validate_single(client)
                if report["traffic_light"] in ("green", "yellow"):
                    ok_count += 1
                else:
                    fail_count += 1
            except ERechnungsAmpelError as exc:
                move.write({"erechnungsampel_last_error": str(exc)})
                if exc.status_code in (401, 402):
                    # A fatura recusada por cota ou chave ainda precisa ser
                    # conferida. Não a apresente como uma reprovação da KoSIT.
                    stop_reason = (
                        _(
                            "Validation stopped because the API key was rejected. "
                            "Check which key is active in your eRechnungsAmpel dashboard."
                        )
                        if exc.status_code == 401
                        else _(
                            "Validation stopped because there are not enough credits. "
                            "Check your balance in your eRechnungsAmpel dashboard."
                        )
                    )
                    break
                fail_count += 1

        if stop_reason:
            msg = stop_reason + " " + _(
                "Current batch · %(ok)d valid · %(fail)d failed · %(skip)d already valid · %(pending)d pending",
                ok=ok_count,
                fail=fail_count,
                skip=skip_count,
                pending=len(unchecked) - ok_count - fail_count,
            )
        else:
            msg = _(
                "Bulk KoSIT validation complete: %(ok)d valid, %(fail)d failed (check invoice details), "
                "%(skip)d skipped (already valid).",
                ok=ok_count,
                fail=fail_count,
                skip=skip_count,
            )
        if capped > 0:
            msg += " " + _(
                "Batch limit is %(limit)d invoices per run (%(extra)d not processed yet).",
                limit=BULK_BATCH_LIMIT,
                extra=capped,
            )

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("eRechnungsAmpel Bulk Validation"),
                "message": msg,
                "type": "warning" if stop_reason or fail_count else "success",
                "sticky": bool(stop_reason or fail_count),
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    def action_erechnungsampel_visualize_pdf(self):
        """Renders the attached e-invoice as a human-readable PDF via POST /v1/visualize."""
        self._erechnungsampel_check_access()
        self.ensure_one()
        client = self._erechnungsampel_get_client()
        try:
            filename, payload = self._erechnungsampel_read_attachment_bytes()
            result = client.visualize_invoice(payload, filename=filename)
        except ERechnungsAmpelError as exc:
            raise UserError(str(exc)) from exc

        pdf_name = result["filename"]
        pdf_b64 = base64.b64encode(result["pdf_bytes"])

        existing = self.env["ir.attachment"].search(
            [
                ("res_model", "=", "account.move"),
                ("res_id", "=", self.id),
                ("name", "=", pdf_name),
            ],
            limit=1,
        )
        if existing:
            existing.write({"datas": pdf_b64, "mimetype": "application/pdf"})
            attachment = existing
        else:
            attachment = self.env["ir.attachment"].create(
                {
                    "name": pdf_name,
                    "type": "binary",
                    "datas": pdf_b64,
                    "mimetype": "application/pdf",
                    "res_model": "account.move",
                    "res_id": self.id,
                }
            )

        return {
            "type": "ir.actions.act_url",
            "url": f"/web/content/{attachment.id}?download=true",
            "target": "self",
        }

    def action_erechnungsampel_send_to_inbox(self):
        """Forwards the attached e-invoice to the configured eRechnungsAmpel Inbox (Posteingang)."""
        self._erechnungsampel_check_access()
        self.ensure_one()
        if self.move_type not in INVOICE_MOVE_TYPES:
            raise UserError(
                _("Inbox forwarding is available for customer invoices, vendor bills, and credit notes.")
            )

        raw_inbox = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("account_erechnungsampel.inbox_email", "")
        )
        try:
            inbox_email = normalize_inbox_email(raw_inbox)
        except ERechnungsAmpelError as exc:
            raise UserError(str(exc)) from exc

        if not inbox_email:
            raise UserError(
                _(
                    "No eRechnungsAmpel Inbox address configured. Copy your address from "
                    "erechnungsampel.de/dashboard/inbox into Accounting -> Configuration -> Settings -> eRechnungsAmpel."
                )
            )

        attachment = self._erechnungsampel_find_attachment()
        if not attachment:
            raise UserError(
                _(
                    "No XRechnung XML or ZUGFeRD / Factur-X PDF attachment found on invoice %(name)s.",
                    name=self.name or str(self.id),
                )
            )

        mail_vals = {
            "subject": _("Odoo E-Invoice: %(name)s", name=self.name or str(self.id)),
            "email_to": inbox_email,
            "body_html": _(
                "<p>E-invoice %(file)s forwarded from Odoo (%(move)s).</p>",
                file=escape(attachment.name or ""),
                move=escape(self.name or str(self.id)),
            ),
            "attachment_ids": [(4, attachment.id)],
            "auto_delete": True,
        }
        email_from = self.company_id.email or self.env.user.email_formatted
        if email_from:
            mail_vals["email_from"] = email_from

        mail = self.env["mail.mail"].create(mail_vals)
        try:
            mail.send(raise_exception=True)
        except Exception as exc:
            raise UserError(
                _(
                    "Could not send %(file)s to %(inbox)s. Please verify your Odoo Outgoing Mail Server "
                    "configuration (Settings -> Technical -> Outgoing Mail Servers). Details: %(err)s",
                    file=attachment.name or "",
                    inbox=inbox_email,
                    err=str(exc),
                )
            ) from exc

        self.message_post(
            body=escape(
                _(
                    "eRechnungsAmpel: E-invoice %(file)s queued for Inbox %(inbox)s.",
                    file=attachment.name or "",
                    inbox=inbox_email,
                )
            )
        )

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Sent to eRechnungsAmpel Inbox"),
                "message": _(
                    "Queued %(file)s for %(inbox)s.",
                    file=attachment.name or "",
                    inbox=inbox_email,
                ),
                "type": "success",
                "sticky": False,
            },
        }
