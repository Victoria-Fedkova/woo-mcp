from datetime import date

from woo_mcp.analytics import is_low_stock, sales_report


def order(status, total, items, day="2026-12-01", email="a@example.com", refunds=()):
    return {
        "status": status,
        "total": total,
        "currency": "EUR",
        "date_created": f"{day}T10:00:00",
        "billing": {"email": email},
        "line_items": [{"product_id": pid, "name": f"P{pid}", "quantity": q, "total": t} for pid, q, t in items],
        "refunds": [{"total": r} for r in refunds],
    }


def test_sales_report_counts_only_paid_orders_and_subtracts_refunds():
    orders = [
        order("completed", "30.00", [(1, 2, "30.00")], email="A@example.com", refunds=["-10.00"]),
        order("processing", "50.00", [(2, 1, "50.00")], day="2026-12-02", email="a@example.com"),
        order("on-hold", "15.00", [(1, 1, "15.00")], day="2026-12-02", email="b@example.com"),
        order("cancelled", "999.00", [(3, 9, "999.00")]),
        order("pending", "5.00", [(3, 1, "5.00")]),
    ]
    report = sales_report(orders, date(2026, 12, 1), date(2026, 12, 3), top=2)
    assert report["paid_orders"] == 3
    assert report["gross_revenue"] == "95.00"
    assert report["refunds"] == "10.00"
    assert report["net_revenue"] == "85.00"
    assert report["average_order_value"] == "31.67"
    assert report["unique_customers"] == 2
    assert report["currency"] == "EUR"
    assert report["orders_by_status"] == {"cancelled": 1, "completed": 1, "on-hold": 1, "pending": 1, "processing": 1}
    assert [p["product_id"] for p in report["top_products"]] == [2, 1]
    assert report["top_products"][1] == {"product_id": 1, "name": "P1", "quantity": 3, "revenue": "45.00"}
    assert report["daily"] == [
        {"date": "2026-12-01", "orders": 1, "revenue": "30.00"},
        {"date": "2026-12-02", "orders": 2, "revenue": "65.00"},
    ]


def test_sales_report_with_no_sales():
    report = sales_report([], date(2026, 12, 1), date(2026, 12, 2))
    assert report["paid_orders"] == 0
    assert report["average_order_value"] == "0.00"
    assert report["top_products"] == []


def test_low_stock_rules():
    assert is_low_stock({"stock_status": "outofstock", "manage_stock": False}, 5)
    assert is_low_stock({"stock_status": "instock", "manage_stock": True, "stock_quantity": 5}, 5)
    assert not is_low_stock({"stock_status": "instock", "manage_stock": True, "stock_quantity": 6}, 5)
    assert not is_low_stock({"stock_status": "instock", "manage_stock": False, "stock_quantity": None}, 5)
