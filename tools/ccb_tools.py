from tools.db import select


def get_account(customer_id): return select("ccb", "SELECT * FROM account WHERE customer_id=?", (customer_id,))
def get_bills(customer_id): return select("ccb", "SELECT * FROM bill WHERE customer_id=? ORDER BY period_end DESC", (customer_id,))
def get_calc_log(bill_id): return select("ccb", "SELECT * FROM bill_calc_log WHERE bill_id=? ORDER BY step_no", (bill_id,))
