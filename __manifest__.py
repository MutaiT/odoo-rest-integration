# -*- coding: utf-8 -*-
{
    "name": "REST Integration Practice (API v1)",
    "version": "1.0.0",
    "category": "Tools",
    "summary": "Practice REST API integration: customers + sales orders",
    "depends": ["base", "sale_management", "account", "stock"],
    "data": [
        "security/ir.model.access.csv",
        "views/api_key_views.xml",
    ],
    "application": False,
    "installable": True,
}