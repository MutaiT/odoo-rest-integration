import json
import uuid
import logging
from odoo import http
from odoo.http import request
from odoo.exceptions import UserError, ValidationError, AccessError

_logger = logging.getLogger(__name__)


def _json_response(payload, status=200):
    return request.make_response(
        json.dumps(payload),
        headers=[("Content-Type", "application/json")],
        status=status,
    )


def _get_request_json():
    try:
        raw = request.httprequest.data.decode("utf-8") if request.httprequest.data else "{}"
        return json.loads(raw or "{}")
    except Exception:
        return None


def _auth_or_reject(request_id):
    api_key = request.httprequest.headers.get("X-API-Key")
    if not api_key:
        return (False, None, _json_response({"success": False, "error": "Missing API key", "code": "AUTH_MISSING"}, 401))

    key_rec = request.env["api.key"].sudo().search([("key", "=", api_key)], limit=1)
    if not key_rec:
        return (False, None, _json_response({"success": False, "error": "Invalid API key", "code": "AUTH_INVALID"}, 401))
    if not key_rec.active:
        return (False, None, _json_response({"success": False, "error": "API key inactive", "code": "AUTH_INACTIVE"}, 403))

    return (True, key_rec, None)


def _log_error(request_id, action, err, external_id=None):
    _logger.exception(
        "[APIv1] ERROR request_id=%s action=%s external_id=%s error=%s",
        request_id, action, external_id, err
    )


def _log_request(request_id, action, external_id=None, extra=None):
    _logger.info(
        "[APIv1] request_id=%s action=%s external_id=%s extra=%s",
        request_id, action, external_id, extra or {}
    )


def _sudo_company(model_name, company):
    # Build a recordset in sudo with company context enforced
    return request.env[model_name].sudo().with_context(
        allowed_company_ids=[company.id],
        force_company=company.id,
    )

def _get_integration_company():
    return request.env["res.company"].sudo().browse(1)


class ApiV1Controller(http.Controller):

    # ---------- CUSTOMER UPSERT ----------
    @http.route("/api/v1/customers", type="http", auth="public", methods=["POST"], csrf=False)
    def upsert_customer(self, **kwargs):
        request_id = str(uuid.uuid4())
        ok, key_rec, resp = _auth_or_reject(request_id)
        if not ok:
            return resp

        data = _get_request_json()
        if data is None:
            return _json_response({"success": False, "error": "Invalid JSON", "code": "BAD_JSON", "request_id": request_id}, 400)

        external_id = (data.get("external_id") or "").strip()
        name = (data.get("name") or "").strip()

        if not external_id:
            return _json_response({"success": False, "error": "external_id is required", "code": "VALIDATION_ERROR", "request_id": request_id}, 400)
        if not name:
            return _json_response({"success": False, "error": "name is required", "code": "VALIDATION_ERROR", "request_id": request_id}, 400)

        addr = data.get("address") or {}
        country_code = (addr.get("country_code") or "").strip().upper()

        country_id = False
        if country_code:
            country = request.env["res.country"].sudo().search([("code", "=", country_code)], limit=1)
            country_id = country.id if country else False

        vals = {
            "name": name,
            "email": data.get("email"),
            "phone": data.get("phone"),
            "vat": data.get("vat"),
            "street": addr.get("street"),
            "city": addr.get("city"),
            "country_id": country_id,
            "x_external_id": external_id,  # ✅ canonical field
            "company_type": "company",
        }

        Partner = request.env["res.partner"].sudo()
        partner = Partner.search([("x_external_id", "=", external_id)], limit=1)  # ✅
        if partner:
            partner.write({k: v for k, v in vals.items() if v is not None})
            msg = "Customer updated"
        else:
            partner = Partner.create({k: v for k, v in vals.items() if v is not None})
            msg = "Customer created"

        return _json_response({
            "success": True,
            "request_id": request_id,
            "odoo_id": partner.id,
            "external_id": external_id,  # keep API contract: payload field name stays external_id
            "message": msg,
        }, 200)

    # ---------- ORDER CREATE (IDEMPOTENT) ----------
    @http.route("/api/v1/orders", type="http", auth="public", methods=["POST"], csrf=False)
    def create_order(self, **kwargs):
        request_id = str(uuid.uuid4())
        ok, key_rec, resp = _auth_or_reject(request_id)
        if not ok:
            return resp

        data = _get_request_json()
        if data is None:
            return _json_response({"success": False, "error": "Invalid JSON", "code": "BAD_JSON", "request_id": request_id}, 400)

        external_id = (data.get("external_id") or "").strip()
        cust_external_id = (data.get("customer_external_id") or "").strip()
        lines = data.get("lines") or []

        if not external_id:
            return _json_response({"success": False, "error": "external_id is required", "code": "VALIDATION_ERROR", "request_id": request_id}, 400)
        if not cust_external_id:
            return _json_response({"success": False, "error": "customer_external_id is required", "code": "VALIDATION_ERROR", "request_id": request_id}, 400)
        if not isinstance(lines, list) or not lines:
            return _json_response({"success": False, "error": "lines must be a non-empty list", "code": "VALIDATION_ERROR", "request_id": request_id}, 400)

        company = request.env["res.company"].sudo().browse(1)  # TODO (best): determine company from key_rec
        SaleOrder = _sudo_company("sale.order", company)

        # ✅ Idempotency: return existing order if x_external_id already used (scoped by company)
        existing = SaleOrder.search([
            ("x_external_id", "=", external_id),
            ("company_id", "=", company.id),
        ], limit=1)
        if existing:
            return _json_response({
                "success": True,
                "request_id": request_id,
                "odoo_id": existing.id,
                "external_id": external_id,
                "state": existing.state,
                "message": "Order already exists (idempotent hit)",
            }, 200)

        # ✅ Customer lookup by x_external_id
        partner = request.env["res.partner"].sudo().search([("x_external_id", "=", cust_external_id)], limit=1)
        if not partner:
            return _json_response({
                "success": False,
                "request_id": request_id,
                "error": "Customer not found",
                "code": "CUSTOMER_NOT_FOUND",
            }, 404)

        # Currency handling
        currency_code = (data.get("currency") or "").strip().upper()
        currency_id = False
        if currency_code:
            currency = request.env["res.currency"].sudo().search([("name", "=", currency_code)], limit=1)
            currency_id = currency.id if currency else False

        order_vals = {
            "partner_id": partner.id,
            "x_external_id": external_id,  # ✅ canonical field
        }
        if currency_id:
            order_vals["currency_id"] = currency_id

        order = SaleOrder.create(order_vals)

        Product = request.env["product.product"].sudo()

        order_lines = []
        for idx, l in enumerate(lines, start=1):
            sku = (l.get("sku") or "").strip()
            qty = l.get("qty")
            price_unit = l.get("price_unit")

            if not sku:
                return _json_response({"success": False, "request_id": request_id, "error": f"Line {idx}: sku is required", "code": "VALIDATION_ERROR"}, 400)
            if qty is None or qty <= 0:
                return _json_response({"success": False, "request_id": request_id, "error": f"Line {idx}: qty must be > 0", "code": "VALIDATION_ERROR"}, 400)
            if price_unit is None or price_unit < 0:
                return _json_response({"success": False, "request_id": request_id, "error": f"Line {idx}: price_unit must be >= 0", "code": "VALIDATION_ERROR"}, 400)

            product = Product.search([("default_code", "=", sku)], limit=1)
            if not product:
                return _json_response({
                    "success": False,
                    "request_id": request_id,
                    "error": f"Product not found for sku={sku}",
                    "code": "PRODUCT_NOT_FOUND",
                }, 400)

            order_lines.append((0, 0, {
                "order_id": order.id,
                "product_id": product.id,
                "name": l.get("name") or product.display_name,
                "product_uom_qty": qty,
                "price_unit": price_unit,
            }))

        order.write({"order_line": order_lines})

        return _json_response({
            "success": True,
            "request_id": request_id,
            "odoo_id": order.id,
            "external_id": external_id,
            "state": order.state,
            "message": "Order created",
        }, 201)

    # ---------- ORDER STATUS ----------
    @http.route("/api/v1/orders/<string:external_id>", type="http", auth="public", methods=["GET"], csrf=False)
    def get_order(self, external_id, **kwargs):
        request_id = str(uuid.uuid4())
        ok, key_rec, resp = _auth_or_reject(request_id)
        if not ok:
            return resp

        external_id = (external_id or "").strip()
        if not external_id:
            return _json_response({"success": False, "error": "external_id required", "code": "VALIDATION_ERROR", "request_id": request_id}, 400)

        # ✅ search by x_external_id
        company = request.env["res.company"].sudo().browse(1)  # TODO: from key_rec
        SaleOrder = _sudo_company("sale.order", company)
        order = SaleOrder.search([
            ("x_external_id", "=", external_id),
            ("company_id", "=", company.id),
            ], limit=1)
        if not order:
            return _json_response({"success": False, "error": "Order not found", "code": "ORDER_NOT_FOUND", "request_id": request_id}, 404)

        deliveries = [{"picking_name": p.name, "state": p.state} for p in order.picking_ids]
        invoices = [{"name": inv.name, "state": inv.state} for inv in order.invoice_ids]

        return _json_response({
            "success": True,
            "request_id": request_id,
            "external_id": order.x_external_id,  # ✅
            "odoo_id": order.id,
            "state": order.state,
            "amount_total": order.amount_total,
            "customer": {
                "external_id": order.partner_id.x_external_id,  # ✅
                "name": order.partner_id.name,
            },
            "deliveries": deliveries,
            "invoices": invoices,
        }, 200)

    # ---------- ORDER CONFIRM ----------
    @http.route("/api/v1/orders/<string:external_id>/confirm", type="http", auth="public", methods=["POST"], csrf=False)
    def confirm_order(self, external_id, **kwargs):
        request_id = str(uuid.uuid4())
        action = "confirm_order"

        ok, key_rec, resp = _auth_or_reject(request_id)
        if not ok:
            return resp

        external_id = (external_id or "").strip()
        _log_request(request_id, action, external_id=external_id)

        if not external_id:
            return _json_response(
                {"success": False, "request_id": request_id, "error": "external_id required", "code": "VALIDATION_ERROR"},
                400
            )

        try:
            # TODO (best): company = key_rec.company_id
            company = request.env["res.company"].sudo().browse(1)  # temporary hard-force

            Order = _sudo_company("sale.order", company)
            order = Order.search([
            ("x_external_id", "=", external_id),
            ("company_id", "=", company.id),
                ], limit=1)

            if not order:
                return _json_response(
                    {"success": False, "request_id": request_id, "error": "Order not found", "code": "ORDER_NOT_FOUND"},
                    404
                )

            before_state = order.state
            _logger.info(
                "[APIv1] request_id=%s action=%s found_order_id=%s name=%s company_id=%s before_state=%s company.id=%s allowed_company_ids=%s",
                request_id, action, order.id, order.name, order.company_id.id, before_state,
                company.id, Order.env.context.get("allowed_company_ids")
            )

            if before_state == "cancel":
                return _json_response(
                    {"success": False, "request_id": request_id, "error": "Cannot confirm a cancelled order", "code": "INVALID_STATE"},
                    400
                )

            if before_state in ("sale", "done"):
                return _json_response({
                    "success": True,
                    "request_id": request_id,
                    "external_id": order.x_external_id,  # ✅
                    "odoo_id": order.id,
                    "state": before_state,
                    "message": "Order already confirmed",
                }, 200)

            order.action_confirm()

            Order.env.cr.flush()
            order = Order.browse(order.id)   # re-wrap recordset
            after_state = order.state

            _logger.info(
                "[APIv1] request_id=%s action=%s external_id=%s after_state=%s pickings=%s invoices=%s",
                request_id, action, external_id, after_state, order.picking_ids.ids, order.invoice_ids.ids
            )

            if after_state == before_state:
                return _json_response({
                    "success": False,
                    "request_id": request_id,
                    "error": "Confirm did not change order state",
                    "code": "CONFIRM_NO_STATE_CHANGE",
                    "details": {
                        "order_id": order.id,
                        "company_id": order.company_id.id,
                        "before": before_state,
                        "after": after_state,
                    }
                }, 500)

            return _json_response({
                "success": True,
                "request_id": request_id,
                "external_id": order.x_external_id,  # ✅
                "odoo_id": order.id,
                "state": after_state,
                "message": "Order confirmed",
            }, 200)

        except (UserError, ValidationError, AccessError) as e:
            _log_error(request_id, action, e, external_id=external_id)
            return _json_response(
                {"success": False, "request_id": request_id, "error": str(e), "code": "CONFIRM_FAILED"},
                400
            )
        except Exception as e:
            _log_error(request_id, action, e, external_id=external_id)
            return _json_response(
                {"success": False, "request_id": request_id, "error": "Unexpected server error", "code": "SERVER_ERROR"},
                500
            )