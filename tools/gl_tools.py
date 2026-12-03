from tools.db import select


def get_postings(customer_id): return select("gl", "SELECT * FROM posting WHERE customer_id=?", (customer_id,))
def get_credit_notes(customer_id): return select("gl", "SELECT * FROM credit_note WHERE customer_id=?", (customer_id,))
