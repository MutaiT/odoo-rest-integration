from odoo import models, fields

class ApiKey(models.Model):
    _name = "api.key"
    _description = "API Key"
    _rec_name = "name"

    name = fields.Char(required=True)
    key = fields.Char(required=True, index=True)
    active = fields.Boolean(default=True)