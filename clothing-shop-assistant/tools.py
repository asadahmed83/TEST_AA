"""Tools the shop assistant can call. Each one reads the shop's own data files."""

import json
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
LOW_STOCK = 3  # 1-3 items left counts as "low stock"
CLOTHING_SIZES = ["S", "M", "L", "XL", "XXL"]


def load_products():
    return json.loads((DATA_DIR / "products.json").read_text(encoding="utf-8"))


def load_delivery():
    return json.loads((DATA_DIR / "delivery.json").read_text(encoding="utf-8"))


def stock_status(qty):
    if qty <= 0:
        return "sold out"
    if qty <= LOW_STOCK:
        return "low stock"
    return "in stock"


def _summary(p):
    total = sum(p["stock"].values())
    return {
        "id": p["id"],
        "name": p["name"],
        "category": p["category"],
        "style": p["style"],
        "price": p["price"],
        "colours": p["colours"],
        "material": p["material"],
        "sizes_in_stock": [s for s, q in p["stock"].items() if q > 0],
        "status": stock_status(total),
    }


def _find(product):
    """Find one product by id (MC-001) or by name (exact first, then partial)."""
    if not product or not str(product).strip():
        raise ValueError("Please give a product id or name.")
    key = str(product).strip().lower()
    products = load_products()
    for p in products:
        if p["id"].lower() == key or p["name"].lower() == key:
            return p
    matches = [p for p in products if key in p["name"].lower()]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        names = ", ".join(m["name"] for m in matches)
        raise ValueError(f"'{product}' matches several products: {names}. Please be more specific.")
    raise ValueError(f"No product called '{product}' in the catalog.")


def _norm_size(size):
    s = str(size).strip().upper()
    aliases = {"SMALL": "S", "MEDIUM": "M", "LARGE": "L", "EXTRA LARGE": "XL", "X-LARGE": "XL",
               "2XL": "XXL", "XX-LARGE": "XXL", "ONE SIZE": "One Size", "ONESIZE": "One Size"}
    return aliases.get(s, s)


# ---------- the tools ----------

def search_products(query=None, category=None, style=None, colour=None, material=None,
                    size=None, max_price=None, in_stock_only=False):
    results = []
    for p in load_products():
        if query:
            words = str(query).lower().split()
            text = f"{p['name']} {p['description']} {p['category']} {p['style']}".lower()
            if not all(w in text for w in words):
                continue
        if category and category.lower() != p["category"].lower():
            continue
        if style and style.lower() != p["style"].lower():
            continue
        if colour and not any(colour.lower() in c.lower() for c in p["colours"]):
            continue
        if material and material.lower() != p["material"].lower():
            continue
        if max_price is not None and p["price"] > float(max_price):
            continue
        if size:
            sz = _norm_size(size)
            if p["stock"].get(sz, 0) <= 0:
                continue
        if in_stock_only and sum(p["stock"].values()) <= 0:
            continue
        results.append(_summary(p))
    return {"count": len(results), "products": results}


def get_product(product):
    p = _find(product)
    details = dict(p)
    details["stock_by_size"] = {s: {"qty": q, "status": stock_status(q)} for s, q in p["stock"].items()}
    del details["stock"]
    return details


def check_stock(product, size=None):
    p = _find(product)
    if size:
        sz = _norm_size(size)
        if sz not in p["stock"]:
            raise ValueError(f"{p['name']} is not made in size '{size}'. Sizes: {', '.join(p['stock'])}.")
        q = p["stock"][sz]
        return {"product": p["name"], "id": p["id"], "size": sz, "qty": q, "status": stock_status(q)}
    return {"product": p["name"], "id": p["id"],
            "sizes": {s: {"qty": q, "status": stock_status(q)} for s, q in p["stock"].items()}}


def get_delivery_info():
    return load_delivery()


def calculate_shipping(order_total, method="standard"):
    d = load_delivery()
    total = float(order_total)
    if total < 0:
        raise ValueError("Order total can't be negative.")
    method = (method or "standard").lower()
    if method not in d["methods"]:
        raise ValueError("Method must be 'standard' or 'express'.")
    m = d["methods"][method]
    free = method == "standard" and total > d["free_standard_shipping_over"]
    cost = 0.0 if free else m["price"]
    return {
        "method": m["name"],
        "order_total": round(total, 2),
        "shipping_cost": cost,
        "free_shipping": free,
        "grand_total": round(total + cost, 2),
        "business_days": m["business_days"],
    }


# ---------- schemas the AI sees ----------

TOOLS = [
    {
        "name": "search_products",
        "description": "Search the shop catalog. All filters are optional; combine them as needed. "
                       "Returns matching products with price, colours, material and sizes in stock.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Words to look for in the name or description, e.g. 'oxford' or 'hoodie'."},
                "category": {"type": "string", "enum": ["Shirts", "T-Shirts", "Trousers", "Jeans", "Jackets", "Knitwear", "Accessories"]},
                "style": {"type": "string", "enum": ["Casual", "Smart", "Formal", "Sport"]},
                "colour": {"type": "string"},
                "material": {"type": "string", "enum": ["cotton", "mix", "silk"]},
                "size": {"type": "string", "description": "Only return products with this size in stock: S, M, L, XL, XXL or One Size."},
                "max_price": {"type": "number", "description": "Maximum price in USD."},
                "in_stock_only": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_product",
        "description": "Get full details for one product: description, price, colours, material and stock for every size.",
        "input_schema": {
            "type": "object",
            "properties": {"product": {"type": "string", "description": "Product id (e.g. MC-001) or name."}},
            "required": ["product"],
            "additionalProperties": False,
        },
    },
    {
        "name": "check_stock",
        "description": "Check stock for a product, either for one size or for all sizes.",
        "input_schema": {
            "type": "object",
            "properties": {
                "product": {"type": "string", "description": "Product id or name."},
                "size": {"type": "string", "description": "S, M, L, XL, XXL or One Size. Leave out for all sizes."},
            },
            "required": ["product"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_delivery_info",
        "description": "Get the shop's shipping area, shipping methods, prices, delivery times, free-shipping rule and returns policy.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "calculate_shipping",
        "description": "Work out the shipping cost and grand total for a basket total in USD.",
        "input_schema": {
            "type": "object",
            "properties": {
                "order_total": {"type": "number", "description": "Basket total in USD before shipping."},
                "method": {"type": "string", "enum": ["standard", "express"]},
            },
            "required": ["order_total"],
            "additionalProperties": False,
        },
    },
]

FUNCTIONS = {
    "search_products": search_products,
    "get_product": get_product,
    "check_stock": check_stock,
    "get_delivery_info": get_delivery_info,
    "calculate_shipping": calculate_shipping,
}


def execute_tool(name, args):
    """Run a tool by name. Returns (json_text, is_error)."""
    fn = FUNCTIONS.get(name)
    if fn is None:
        return json.dumps({"error": f"Unknown tool '{name}'."}), True
    try:
        return json.dumps(fn(**(args or {}))), False
    except (ValueError, TypeError) as e:
        return json.dumps({"error": str(e)}), True
