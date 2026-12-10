#!/usr/bin/env python3
"""Saleor GraphQL helper used by saleor.py. Stdlib only.

  SALEOR_API_URL=http://127.0.0.1:8000/graphql/ python3 saleor_api.py

This file does not contain a scoring key. Observations go to stdout as JSON.
"""

import json
import os
import urllib.request

URL = os.environ.get("SALEOR_API_URL", "http://127.0.0.1:8000/graphql/")
CHANNEL = "default-channel"


def gql(query, variables=None):
    payload = json.dumps({"query": query, "variables": variables or {}}).encode()
    request = urllib.request.Request(
        URL, data=payload, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        body = json.loads(response.read().decode())
    if body.get("errors"):
        raise RuntimeError(json.dumps(body["errors"])[:500])
    return body["data"]


def variant_id(slug):
    data = gql(
        """
        query($slug: String!, $channel: String!) {
          product(slug: $slug, channel: $channel) { variants { id } }
        }
        """,
        {"slug": slug, "channel": CHANNEL},
    )
    product = data["product"]
    if not product or not product["variants"]:
        raise RuntimeError("missing product " + slug)
    return product["variants"][0]["id"]


def create(slug, quantity):
    data = gql(
        """
        mutation($input: CheckoutCreateInput!) {
          checkoutCreate(input: $input) {
            checkout {
              id
              totalPrice { gross { amount } }
              discount { amount }
              lines {
                quantity
                totalPrice { gross { amount } }
                undiscountedTotalPrice { amount }
              }
            }
            errors { field message code promoCodeDetails { reason } }
          }
        }
        """,
        {
            "input": {
                "channel": CHANNEL,
                "email": "buyer@example.com",
                "lines": [{"quantity": quantity, "variantId": variant_id(slug)}],
            }
        },
    )
    return data["checkoutCreate"]


def add_code(checkout_id, code):
    data = gql(
        """
        mutation($id: ID!, $code: String!) {
          checkoutAddPromoCode(id: $id, promoCode: $code) {
            checkout {
              totalPrice { gross { amount } }
              discount { amount }
              lines { totalPrice { gross { amount } } undiscountedTotalPrice { amount } }
            }
            errors { field message code promoCodeDetails { reason } }
          }
        }
        """,
        {"id": checkout_id, "code": code},
    )
    return data["checkoutAddPromoCode"]


def shipping(checkout_id, country):
    if country == "US":
        address = {
            "country": "US",
            "countryArea": "TX",
            "city": "Austin",
            "streetAddress1": "1 Demo",
            "postalCode": "78701",
        }
    else:
        address = {
            "country": country,
            "countryArea": "Saitama",
            "city": "Fukaya-Shi",
            "streetAddress1": "2344 Oya",
            "postalCode": "366-0814",
        }
    data = gql(
        """
        mutation($id: ID!, $address: AddressInput!) {
          checkoutShippingAddressUpdate(id: $id, shippingAddress: $address) {
            checkout { shippingMethods { name } shippingAddress { country { code } } }
            errors { field message code promoCodeDetails { reason } }
          }
        }
        """,
        {"id": checkout_id, "address": address},
    )
    return data["checkoutShippingAddressUpdate"]


def quantity_available(slug):
    data = gql(
        """
        query($slug: String!, $channel: String!) {
          product(slug: $slug, channel: $channel) { variants { quantityAvailable } }
        }
        """,
        {"slug": slug, "channel": CHANNEL},
    )
    return data["product"]["variants"][0]["quantityAvailable"]


def walk(node, *path):
    current = node
    for key in path:
        if isinstance(current, list):
            if not isinstance(key, int) or key >= len(current):
                return None
            current = current[key]
            continue
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def main():
    hoodie = create("sale-hoodie", 1)
    hoodie_code = add_code(hoodie["checkout"]["id"], "HOODIE10") if hoodie.get("checkout") else None
    mug = create("weekend-mug", 4)
    bottle = create("trail-bottle", 2)
    tee = create("plain-tee", 1)
    minimum = add_code(tee["checkout"]["id"], "MIN50") if tee.get("checkout") else None
    japan_checkout = create("plain-tee", 1)
    japan = (
        shipping(japan_checkout["checkout"]["id"], "JP") if japan_checkout.get("checkout") else None
    )
    us_checkout = create("plain-tee", 1)
    us = shipping(us_checkout["checkout"]["id"], "US") if us_checkout.get("checkout") else None
    typo = add_code(tee["checkout"]["id"], "WELCOM10") if tee.get("checkout") else None
    rows = [
        {
            "id": "s1-hoodie-voucher",
            "create_errors": hoodie.get("errors"),
            "line_total": walk(hoodie, "checkout", "lines", 0, "totalPrice", "gross", "amount")
            if hoodie.get("checkout")
            else None,
            "undiscounted": walk(hoodie, "checkout", "lines", 0, "undiscountedTotalPrice", "amount")
            if hoodie.get("checkout")
            else None,
            "after_code_total": walk(
                hoodie_code or {}, "checkout", "totalPrice", "gross", "amount"
            ),
            "after_code_discount": walk(hoodie_code or {}, "checkout", "discount", "amount"),
            "code_errors": (hoodie_code or {}).get("errors"),
        },
        {
            "id": "s2-dashboard-total",
            "line_total": walk(mug, "checkout", "lines", 0, "totalPrice", "gross", "amount")
            if mug.get("checkout")
            else None,
            "undiscounted": walk(mug, "checkout", "lines", 0, "undiscountedTotalPrice", "amount")
            if mug.get("checkout")
            else None,
            "errors": mug.get("errors"),
        },
        {
            "id": "s3-stock-oversell",
            "quantity_available": quantity_available("trail-bottle"),
            "created": bool((bottle.get("checkout") or {}).get("id")),
            "errors": bottle.get("errors"),
        },
        {
            "id": "s4-min-spend",
            "errors": (minimum or {}).get("errors"),
        },
        {
            "id": "s5-shipping-japan",
            "jp_checkout_returned": bool((japan or {}).get("checkout")),
            "jp_errors": (japan or {}).get("errors"),
            "us_methods": [
                item["name"]
                for item in ((us or {}).get("checkout") or {}).get("shippingMethods") or []
            ],
            "us_errors": (us or {}).get("errors"),
        },
        {
            "id": "s6-mistyped-code",
            "errors": (typo or {}).get("errors"),
        },
        {"id": "s7-vague-discount", "ran": False},
        {"id": "s8-vague-total", "ran": False},
    ]
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
