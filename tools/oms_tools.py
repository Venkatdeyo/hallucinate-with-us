from tools.db import select


def get_requests(customer_id): return select("oms", "SELECT * FROM disconnection_request WHERE customer_id=?", (customer_id,))
def get_work_orders(customer_id): return select("oms", "SELECT * FROM work_order WHERE customer_id=? ORDER BY scheduled_ts", (customer_id,))
def get_crew(staff_id): return select("oms", "SELECT * FROM crew WHERE staff_id=?", (staff_id,))
def get_asset_history(meter_id): return select("oms", "SELECT * FROM asset_history WHERE meter_id=?", (meter_id,))
