from scripts.check_benchmark import replay


def test_independent_deadline_control():
    days = ["2018-01-02 09:00:00", "2018-01-03 09:00:00"]
    base = dict(order_purchase_timestamp=days[0], order_delivered_customer_date="2018-01-04 00:00:00",
                order_estimated_delivery_date="2018-01-03 00:00:00",
                order_delivered_carrier_date="", order_status="delivered")
    rows = [dict(base, order_id="01"), dict(base, order_id="02", order_status="canceled"),
            dict(base, order_id="03", order_delivered_customer_date=days[0])]
    controls, totals = replay(rows, days, "2018-02-01 00:00:00")
    assert totals == {"orders": 2, "snapshots": 4, "unknown": 1, "late": 1}
    assert controls["once"]["median_hours"] == 39
    assert controls["once"]["used"] == 2 and controls["daily"]["repeats"] == 2
