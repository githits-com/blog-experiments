"""Fixed inputs for the golden replies: one per verdict type. Used by test_live.py and to regenerate golden/*.txt."""

TARGET = "github:githits-com/saleor-demo@9464e2c99f2c6b4612a53e542ae48f8fbad41543"
USAGE = {
    "total": 18647,
    "input": 18267,
    "cached": 512,
    "output": 380,
    "cost_usd": 0.002669,
    "calls": 7,
    "errors": 0,
}

REPRODUCED = {
    "ticket": {"id": "SD-2401", "text": "HOODIE10 rejected on the sale hoodie."},
    "result": {
        "verdict": "reproduced",
        "why": "HOODIE10 is rejected on the sale hoodie but applies on the classic hoodie.",
        "model": "deepseek/deepseek-v4.1-flash",
        "fix_repo": "githits-com/saleor-demo",
        "times": {"total_s": 8.1},
        "usage": USAGE,
        "githits": ["search"] * 12,
        "checks": [
            {
                "step": {"flow": "create_checkout", "role": "bug"},
                "call": "checkoutCreate sale-hoodie x1",
                "saw": {
                    "checkout_created": True,
                    "line_total": 30.0,
                    "undiscounted_line_total": 40.0,
                    "errors": [],
                },
            },
            {
                "step": {"flow": "add_promo_code", "role": "bug"},
                "call": "checkoutAddPromoCode HOODIE10",
                "saw": {
                    "total_after_code": None,
                    "discount": None,
                    "errors": [
                        {"code": "VOUCHER_NOT_APPLICABLE", "reason": "NO_ELIGIBLE_PRODUCTS"}
                    ],
                },
            },
            {
                "step": {"flow": "add_promo_code", "role": "control"},
                "call": "checkoutAddPromoCode HOODIE10",
                "saw": {"total_after_code": 36.0, "discount": 4.0, "errors": []},
            },
        ],
        "root_cause": {
            "repo": "githits-com/saleor-demo",
            "file": "saleor/discount/utils/voucher.py",
            "lines": [335, 336],
            "symbol": "get_discounted_lines",
            "target": TARGET,
            "why": "skips any line that already has a catalogue discount",
            "excerpt": [
                "335:             if line_info.get_catalogue_discounts():",
                "336:                 continue",
            ],
            "related": [
                {
                    "repo": "githits-com/saleor-demo",
                    "file": "saleor/checkout/utils.py",
                    "lines": [569, 571],
                    "symbol": "_get_products_voucher_discount",
                    "target": TARGET,
                    "why": "no eligible lines left, so it raises NotApplicable",
                    "excerpt": [
                        "569:     if not prices:",
                        '570:         msg = "This offer is only valid for selected items."',
                        "571:         raise NotApplicable(msg, reason=PromoCodeRejectionReason.NO_ELIGIBLE_PRODUCTS)",
                    ],
                },
            ],
        },
        "writeup": {
            "confidence": "high",
            "summary": "HOODIE10 skips sale items, so the sale hoodie gets no discount.",
            "found": [
                {
                    "observed": "sale hoodie: VOUCHER_NOT_APPLICABLE, total stays 30",
                    "expected": "10% off, total 27 (classic hoodie control: 40 to 36)",
                }
            ],
            "next_step": "Core team fixes the eligibility filter.",
        },
    },
    "issue": {
        "action": "linked",
        "url": "https://github.com/githits-com/saleor-demo/issues/16",
        "number": 16,
    },
}

COULD_NOT = {
    "ticket": {"id": "SD-2404", "text": "MIN50 did not apply."},
    "result": {
        "verdict": "could not reproduce",
        "why": "MIN50 needs a 50 dollar minimum; the cart was 12.",
        "model": "deepseek/deepseek-v4.1-flash",
        "fix_repo": None,
        "times": {"total_s": 3.4},
        "usage": USAGE,
        "githits": [],
        "checks": [
            {
                "step": {"flow": "add_promo_code", "role": "bug"},
                "call": "checkoutAddPromoCode MIN50",
                "saw": {
                    "errors": [
                        {"code": "VOUCHER_NOT_APPLICABLE", "reason": "MIN_SPENT_NOT_REACHED"}
                    ]
                },
            },
            {
                "step": {"flow": "add_promo_code", "role": "control"},
                "call": "checkoutAddPromoCode MIN50",
                "saw": {"total_after_code": 54.0, "discount": 6.0, "errors": []},
            },
        ],
        "root_cause": None,
        "writeup": {
            "confidence": "high",
            "summary": "Works as designed: MIN50 has a 50 dollar minimum spend.",
            "found": [
                {
                    "observed": "12 dollar cart: MIN_SPENT_NOT_REACHED",
                    "expected": "rejected below 50",
                }
            ],
            "next_step": "Support can tell the customer MIN50 needs a 50 dollar order.",
        },
    },
    "issue": {"action": "none", "why": "no issue: not reproduced with a root cause"},
}

NOT_ENOUGH = {
    "ticket": {"id": "SD-2407", "text": "The discount did not work on my order."},
    "result": {
        "verdict": "not enough information",
        "why": "The ticket names no code, product, or order.",
        "model": "deepseek/deepseek-v4.1-flash",
        "fix_repo": None,
        "times": {"total_s": 1.2},
        "usage": dict(USAGE, total=560, input=520, cached=384, output=40, cost_usd=0.00004),
        "githits": [],
        "checks": [],
        "root_cause": None,
        "writeup": None,
    },
    "issue": {"action": "none", "why": "no issue: not reproduced with a root cause"},
}

CASES = {
    "reproduced": REPRODUCED,
    "could-not-reproduce": COULD_NOT,
    "not-enough-information": NOT_ENOUGH,
}
