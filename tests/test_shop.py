from datetime import date

from kestrel.shop import Shop


def test_order_found_and_missing():
    shop = Shop.load()
    assert shop.order("K-1003")["status"] == "shipped"
    assert shop.order("K-9999") is None


def test_stock_case_insensitive():
    shop = Shop.load()
    assert shop.stock("ridge 2 TENT")["in_stock"] == 4
    assert shop.stock("hammock") is None


def test_today_is_a_date():
    assert Shop.load().today == date(2026, 12, 1)
