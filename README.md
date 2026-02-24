
---

# 📦 Odoo Custom REST Integration Module

**Module:** `rest_integration_practice`
**Author:** Timothy Kibet Mutai
**Purpose:** Deep architectural understanding of ERP integration design using Odoo.

---

# 🎯 Project Objective

This module implements a custom REST API layer on top of Odoo to explore and demonstrate:

* Odoo ORM behavior inside HTTP controllers
* Transaction lifecycle management
* Multi-company enforcement
* Idempotent integration design
* Workflow transitions via `action_confirm()`
* Secure external system communication

The goal is not configuration-level usage of Odoo, but a deep backend engineering understanding of how ERP integrations should be designed.

---

# 🏗️ Architecture Overview

## 1️⃣ Integration Philosophy

This module follows strict ERP integration principles:

* External systems never depend on internal Odoo database IDs.
* All integration records are identified using `x_external_id`.
* Endpoints are idempotent.
* Multi-company behavior is explicitly enforced.
* Every request is authenticated.
* Workflow transitions are validated and observable.

---

# 🔐 Authentication

All endpoints require:

```
X-API-Key: <your_api_key>
```

API keys are stored in:

```
model: api.key
```

Authentication Flow:

1. Extract `X-API-Key` header
2. Validate existence
3. Validate active status
4. Execute request using `sudo()` privileges

---

# 🏢 Multi-Company Enforcement

The integration enforces company isolation by executing all operations under a specific company context.

```python
def _sudo_company(model_name, company):
    return request.env[model_name].sudo().with_context(
        allowed_company_ids=[company.id],
        force_company=company.id,
    )
```

Why explicit company enforcement?

Because in Odoo, the following are company-dependent:

* Warehouse configuration
* Accounting configuration
* Property fields
* Record rules
* Stock operations

Explicit company context ensures predictable and safe integration behavior.

---

# 🧾 External Identifier Strategy

The module uses:

```
x_external_id
```

On:

* `res.partner`
* `sale.order`

### Why `x_external_id`?

* Avoids confusion with Odoo XML IDs
* Enables idempotent design
* Ensures integration stability
* Decouples external systems from internal database IDs

---

# 🔄 API Endpoints

---

## 🧑 Customer Upsert

### Endpoint

```
POST /api/v1/customers
```

### Behavior

* Search customer by `x_external_id`
* If exists → update
* If not → create

### Response

Returns Odoo ID and confirmation message.

---

## 📦 Create Order (Idempotent)

### Endpoint

```
POST /api/v1/orders
```

### Behavior

* Search order by `(x_external_id, company_id)`
* If exists → return existing record (idempotent hit)
* If not → create draft quotation

### Design Benefits

* Safe against retries
* Prevents duplicate orders
* Guarantees external ID uniqueness per company

---

## 🔍 Get Order Status

### Endpoint

```
GET /api/v1/orders/<external_id>
```

### Returns

* Order state
* Amount total
* Customer information
* Delivery pickings
* Invoices

---

## ✅ Confirm Order

### Endpoint

```
POST /api/v1/orders/<external_id>/confirm
```

### Workflow

1. Validate order existence
2. Guard against invalid states
3. Execute:

   ```python
   order.action_confirm()
   ```
4. Flush transaction
5. Re-browse record to ensure updated state
6. Return final state

This ensures reliable workflow transition inside an HTTP request transaction.

---

# 🧠 Transaction Behavior

Each HTTP request in Odoo:

* Runs inside a single database transaction
* Automatically commits if no exception escapes
* Rolls back if an unhandled exception occurs

This module ensures:

* Controlled exception handling
* Clear error responses
* Reliable state transitions

---

# 🛠 Idempotency Design

Idempotency is enforced by:

* Searching by `x_external_id`
* Scoping searches by `company_id`
* Returning existing records if found
* Avoiding duplicate record creation

For production use, SQL constraints are recommended:

```python
_sql_constraints = [
    (
        "sale_order_x_external_id_company_uniq",
        "unique(company_id, x_external_id)",
        "x_external_id must be unique per company."
    )
]
```

---

# 📌 Example API Usage

---

## Create Customer

```bash
curl -X POST http://localhost:8069/api/v1/customers \
  -H "Content-Type: application/json" \
  -H "X-API-Key: abc123" \
  -d '{
        "external_id": "CUST-001",
        "name": "Green Retail Supermarket",
        "email": "retail@example.com"
      }'
```

---

## Create Order

```bash
curl -X POST http://localhost:8069/api/v1/orders \
  -H "Content-Type: application/json" \
  -H "X-API-Key: abc123" \
  -d '{
        "external_id": "SO-9001",
        "customer_external_id": "CUST-001",
        "lines": [
          {
            "sku": "PROD-001",
            "qty": 2,
            "price_unit": 100
          }
        ]
      }'
```

---

## Confirm Order

```bash
curl -X POST http://localhost:8069/api/v1/orders/SO-9001/confirm \
  -H "X-API-Key: abc123"
```

---

# 🧪 Testing & Debugging Strategy

When validating integration:

### Verify Order Existence

```sql
SELECT id, name, state, company_id, x_external_id
FROM sale_order
WHERE x_external_id = 'SO-9001';
```

### Verify Stock Pickings

```sql
SELECT id, state
FROM stock_picking
WHERE sale_id = <order_id>;
```

---

# 🚀 Future Enhancements

* Bind `api.key` to `company_id`
* Enforce SQL uniqueness constraints
* Add request logging model for audit trails
* Implement structured error codes
* Add rate limiting
* Add pagination support
* Generate OpenAPI (Swagger) documentation

---

# 📚 What This Project Demonstrates

This project demonstrates practical backend engineering skills in:

* Odoo ORM internals
* Transaction management
* Multi-company architecture
* Idempotent API design
* Workflow automation
* Secure integration design

---

# 👤 Author

**Timothy Kibet Mutai**
Backend Engineering & ERP Integration
Bachelor of Business in IT