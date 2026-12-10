"""Saleor checks: one scripted GraphQL call per step. Evidence only, no verdict."""

import json
import os

import saleor_api as repro

FLOWS = {
    "create_checkout": '{"flow":"create_checkout","slug":<catalog slug>,"qty":<int>,"as":<optional name>}',
    "add_promo_code": '{"flow":"add_promo_code","code":<code from the ticket>,"checkout":<optional name, default last>}',
    "shipping_address": '{"flow":"shipping_address","country":"US" or "JP","checkout":<optional name>}',
    "stock_check": '{"flow":"stock_check","slug":<catalog slug>}',
}
MAX_STEPS = 8


def api_url():
    url = os.environ.get("SALEOR_API_URL")
    if not url:
        raise SystemExit(
            "Set SALEOR_API_URL (the script's own Saleor, for example http://127.0.0.1:8001/graphql/)"
        )
    repro.URL = url
    return url


def catalog():
    """What a shopper sees: name, slug, unit price, undiscounted price, on sale, stock."""
    api_url()
    data = repro.gql(
        "query($c: String!){ products(first: 20, channel: $c){ edges{ node{ name slug pricing{ onSale "
        "priceRange{ start{ gross{ amount } } } priceRangeUndiscounted{ start{ gross{ amount } } } } "
        "variants{ quantityAvailable } } } } }",
        {"c": repro.CHANNEL},
    )
    w = repro.walk
    return [
        {
            "name": n["name"],
            "slug": n["slug"],
            "unit_price": w(n, "pricing", "priceRange", "start", "gross", "amount"),
            "unit_price_undiscounted": w(
                n, "pricing", "priceRangeUndiscounted", "start", "gross", "amount"
            ),
            "on_sale": w(n, "pricing", "onSale"),
            "quantity_available": w(n, "variants", 0, "quantityAvailable"),
        }
        for n in (e["node"] for e in data["products"]["edges"])
    ]


def _errors(errors):
    return [
        {
            "code": e.get("code"),
            "message": e.get("message"),
            "reason": (e.get("promoCodeDetails") or {}).get("reason"),
        }
        for e in (errors or [])
    ]


def run_step(step, session, slugs):
    """Run one planned step. Returns {"step", "call", "saw"}; never raises."""
    flow, w = step.get("flow"), repro.walk
    try:
        if flow == "create_checkout":
            if (
                step.get("slug") not in slugs
                or not isinstance(step.get("qty"), int)
                or step["qty"] < 1
            ):
                raise ValueError("needs a catalog slug and qty >= 1")
            res = repro.create(step["slug"], step["qty"])
            checkout = res.get("checkout") or {}
            if checkout:
                session[str(step.get("as") or "last")] = session["last"] = checkout["id"]
            line = w(checkout, "lines", 0) or {}
            saw = {
                "checkout_created": bool(checkout),
                "line_total": w(line, "totalPrice", "gross", "amount"),
                "undiscounted_line_total": w(line, "undiscountedTotalPrice", "amount"),
                "errors": _errors(res.get("errors")),
            }
            call = f"checkoutCreate {step['slug']} x{step['qty']}"
        elif flow == "add_promo_code":
            checkout_id = session.get(str(step.get("checkout") or "last"))
            if not checkout_id or not step.get("code"):
                raise ValueError("needs an earlier checkout and a code")
            res = repro.add_code(checkout_id, str(step["code"]))
            checkout = res.get("checkout") or {}
            saw = {
                "total_after_code": w(checkout, "totalPrice", "gross", "amount"),
                "discount": w(checkout, "discount", "amount"),
                "errors": _errors(res.get("errors")),
            }
            call = f"checkoutAddPromoCode {step['code']}"
        elif flow == "shipping_address":
            checkout_id = session.get(str(step.get("checkout") or "last"))
            country = str(step.get("country") or "").upper()
            if not checkout_id or country not in ("US", "JP"):
                raise ValueError("needs an earlier checkout and country US or JP")
            res = repro.shipping(checkout_id, country)
            checkout = res.get("checkout") or {}
            saw = {
                "checkout_returned": bool(checkout),
                "errors": _errors(res.get("errors")),
                "shipping_methods": [m["name"] for m in checkout.get("shippingMethods") or []],
            }
            call = f"checkoutShippingAddressUpdate {country}"
        elif flow == "stock_check":
            if step.get("slug") not in slugs:
                raise ValueError("needs a catalog slug")
            saw, call = (
                {"quantity_available": repro.quantity_available(step["slug"])},
                f"stock {step['slug']}",
            )
        else:
            raise ValueError("unknown flow")
    except Exception as err:  # noqa: BLE001  # record it; the judge sees the failure
        return {"step": step, "call": f"{flow} (not run)", "saw": {"error": str(err)[:200]}}
    return {"step": step, "call": call, "saw": saw}


def run_plan(steps, slugs):
    session = {}
    return [run_step(step, session, slugs) for step in steps[:MAX_STEPS] if isinstance(step, dict)]


def brief(checks):
    return "\n".join(f"- {c['call']} -> {json.dumps(c['saw'], sort_keys=True)}" for c in checks)
