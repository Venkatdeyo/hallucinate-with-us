from tools.db import select


def get_linked_issues(customer_id):
    return select("jira", "SELECT i.*, l.relation FROM issue i JOIN issue_link l USING(issue_key) WHERE l.customer_id=?", (customer_id,))
def search_issues(keyword):
    return select("jira", "SELECT *, 'PATTERN_MATCH' AS relation FROM issue WHERE status!='CLOSED' AND lower(summary) LIKE ?",
                  (f"%{keyword.lower()}%",))
