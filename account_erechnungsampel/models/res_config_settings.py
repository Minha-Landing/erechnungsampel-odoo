# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError

from ..services.api_client import (
    DEFAULT_BASE_URL,
    ERechnungsAmpelClient,
    ERechnungsAmpelError,
    normalize_inbox_email,
)


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    erechnungsampel_api_key = fields.Char(
        string="eRechnungsAmpel API Key",
        config_parameter="account_erechnungsampel.api_key",
        help=(
            "API key from your eRechnungsAmpel dashboard (era_live_...). "
            "Included from the Free plan (50 checks/month, up to 2 active keys; "
            "Starter: 500; Pro: 3,000)."
        ),
    )
    erechnungsampel_base_url = fields.Char(
        string="API Base URL",
        config_parameter="account_erechnungsampel.base_url",
        default=DEFAULT_BASE_URL,
        help="Default: https://api.erechnungsampel.de (Frankfurt, Germany).",
    )
    erechnungsampel_language = fields.Selection(
        selection=[
            ("de", "German (Deutsch)"),
            ("en", "English"),
        ],
        string="Report & PDF Language",
        config_parameter="account_erechnungsampel.language",
        default="de",
        help="Language for KoSIT rule explanations and rendered readable PDFs.",
    )
    erechnungsampel_check_vies = fields.Boolean(
        string="Live EU VIES VAT ID check (USt-IdNr.)",
        config_parameter="account_erechnungsampel.check_vies",
        default=False,
        help=(
            "Opt-in: additionally verify seller and buyer EU VAT IDs live against the "
            "European Commission VIES registry (only country code and VAT number are sent to VIES)."
        ),
    )
    erechnungsampel_auto_validate_on_post = fields.Boolean(
        string="Auto-validate e-invoices on post (opt-in)",
        config_parameter="account_erechnungsampel.auto_validate_on_post",
        default=False,
        help=(
            "Opt-in: automatically run KoSIT validation when posting an invoice or vendor bill "
            "that already has an XRechnung XML or ZUGFeRD PDF attached (consumes 1 credit; never blocks posting on network errors)."
        ),
    )
    erechnungsampel_post_chatter = fields.Boolean(
        string="Log validation summary in invoice chatter",
        config_parameter="account_erechnungsampel.post_chatter",
        default=True,
        help="Posts the KoSIT traffic light and ruleset version in the invoice chatter (never logs invoice content).",
    )
    erechnungsampel_inbox_email = fields.Char(
        string="eRechnungsAmpel Inbox Address (Posteingang)",
        config_parameter="account_erechnungsampel.inbox_email",
        help=(
            "Optional: your personal inbox address from erechnungsampel.de/dashboard/inbox "
            "(e.g. abc123@eingang.erechnungsampel.de) to forward Odoo e-invoices for automated "
            "checking and accounting/DATEV forwarding."
        ),
    )

    def set_values(self):
        for rec in self:
            if rec.erechnungsampel_base_url:
                try:
                    rec.erechnungsampel_base_url = ERechnungsAmpelClient._normalize_base_url(
                        rec.erechnungsampel_base_url
                    )
                except ERechnungsAmpelError as exc:
                    raise UserError(str(exc)) from exc
            if rec.erechnungsampel_inbox_email:
                try:
                    rec.erechnungsampel_inbox_email = normalize_inbox_email(
                        rec.erechnungsampel_inbox_email
                    )
                except ERechnungsAmpelError as exc:
                    raise UserError(str(exc)) from exc
        return super().set_values()

    def action_erechnungsampel_test_connection(self):
        """Tests the configured API key via GET /v1/account (consumes 0 credits)."""
        self.ensure_one()
        api_key = (self.erechnungsampel_api_key or "").strip()
        if not api_key:
            api_key = (
                self.env["ir.config_parameter"]
                .sudo()
                .get_param("account_erechnungsampel.api_key", "")
                .strip()
            )
        base_url = (
            self.erechnungsampel_base_url
            or self.env["ir.config_parameter"]
            .sudo()
            .get_param("account_erechnungsampel.base_url", DEFAULT_BASE_URL)
        )
        language = self.erechnungsampel_language or "de"

        client = ERechnungsAmpelClient(
            api_key=api_key,
            base_url=base_url,
            language=language,
        )
        try:
            account = client.get_account()
        except ERechnungsAmpelError as exc:
            raise UserError(str(exc)) from exc

        plan = str(account.get("plan") or "free").capitalize()
        credits_left = account.get("credits", 0)
        tariffs = account.get("tariffs") or {}
        val_cost = tariffs.get("validate", 1)
        vis_cost = tariffs.get("visualize", 1)

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("eRechnungsAmpel Connected"),
                "message": _(
                    "Plan: %(plan)s · Balance: %(credits)s credits "
                    "(Validate: %(val)s, Readable PDF: %(vis)s).",
                    plan=plan,
                    credits=credits_left,
                    val=val_cost,
                    vis=vis_cost,
                ),
                "type": "success",
                "sticky": False,
            },
        }
