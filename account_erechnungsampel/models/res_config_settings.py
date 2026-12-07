# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError

from ..services.api_client import (
    DEFAULT_BASE_URL,
    ERechnungsAmpelClient,
    ERechnungsAmpelError,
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
    erechnungsampel_post_chatter = fields.Boolean(
        string="Log validation summary in invoice chatter",
        config_parameter="account_erechnungsampel.post_chatter",
        default=True,
        help="Posts the KoSIT traffic light and ruleset version in the invoice chatter (never logs invoice content).",
    )

    def action_erechnungsampel_test_connection(self):
        """Tests the configured API key via GET /v1/account (consumes 0 credits)."""
        self.ensure_one()
        # Persist current settings values before running the connection check if key is entered.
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
