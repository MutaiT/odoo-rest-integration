from odoo import models, fields

class SaleOrder(models.Model):
    _inherit = "sale.order"

    external_id = fields.Char(index=True, copy=False)