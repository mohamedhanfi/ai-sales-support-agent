"""Tool block price formatting: customer-style numbers, never raw decimals."""

from decimal import Decimal

from ai.tools.payloads import product_block, variant_block


def test_variant_block_formats_prices_with_commas() -> None:
    block = variant_block(
        block_id="v1",
        variants=[
            {
                "variant_id": 1,
                "size_label": "1 كيلو",
                "servings": 30,
                "price": Decimal("1990.0"),
                "currency": "EGP",
            }
        ],
        product_name="واي بروتين",
        offset=0,
        total=1,
    )

    assert "1,990 EGP" in block["block_text"]
    assert "1990.0" not in block["block_text"]


def test_product_block_formats_price_ranges() -> None:
    block = product_block(
        block_id="p1",
        products=[
            {
                "product_id": 1,
                "name": "واي بروتين",
                "variant_count": 2,
                "min_price": Decimal("1500.0"),
                "max_price": Decimal("4000.0"),
                "currency": "EGP",
                "product_url": "https://example.test/p",
            }
        ],
        offset=0,
        total=1,
    )

    assert "1,500-4,000 EGP" in block["block_text"]
    assert ".0" not in block["block_text"]
