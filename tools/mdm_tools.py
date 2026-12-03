from tools.db import select


def get_meters(customer_id): return select("mdm", "SELECT * FROM meter WHERE customer_id=?", (customer_id,))
def get_reads(customer_id, start, end):
    return select("mdm", "SELECT * FROM read WHERE customer_id=? AND substr(read_ts,1,10) BETWEEN ? AND ? ORDER BY read_ts",
                  (customer_id, start, end))
def get_estimation_log(customer_id): return select("mdm", "SELECT * FROM estimation_log WHERE customer_id=?", (customer_id,))
