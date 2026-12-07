# -*- coding: utf-8 -*-
from odoo import fields, models


class ERechnungsAmpelFinding(models.Model):
    _name = "erechnungsampel.finding"
    _description = "eRechnungsAmpel KoSIT Validation Finding"
    _order = "severity asc, id asc"

    move_id = fields.Many2one(
        comodel_name="account.move",
        string="Invoice",
        required=True,
        ondelete="cascade",
        index=True,
    )
    rule = fields.Char(string="Rule", readonly=True)
    severity = fields.Selection(
        selection=[
            ("error", "Error"),
            ("warning", "Warning"),
        ],
        string="Severity",
        required=True,
        default="error",
        readonly=True,
    )
    field_path = fields.Char(string="Field", readonly=True)
    message = fields.Text(string="Details", readonly=True)
    doc_url = fields.Char(string="Rule Guide", readonly=True)
