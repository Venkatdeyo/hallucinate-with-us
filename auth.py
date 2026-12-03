"""TEST logins only (demo). Passwords are PBKDF2-hashed; replace with SSO/IdP in production."""
import hashlib
import hmac

from seed.master import CUSTOMERS

_SALT = b"utilico-demo-salt"


def _h(pw: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), _SALT, 100_000).hex()


_STAFF = [  # (username, display name, role, password)  TEST ACCOUNTS ONLY
    ("csr.test", "Casey Rivera", "CSR", "Csr@12345"),
    ("csr.test2", "Priya Nair", "CSR", "Csr@23456"),
    ("csr.test3", "Daniel Okoye", "CSR", "Csr@34567"),
    ("csr.test4", "Sofia Marin", "CSR", "Csr@45678"),
    ("csm.test", "Morgan Shah", "CSM", "Csm@12345"),
    ("csm.test2", "Elena Rossi", "CSM", "Csm@23456"),
    ("csm.test3", "Tariq Hassan", "CSM", "Csm@34567"),
]
STAFF_USERS = {u: dict(username=u, name=n, role=r, pw=_h(pw)) for u, n, r, pw in _STAFF}
CUSTOMER_PW = _h("Utilico@123")
TEST_CREDENTIALS = {
    "CSR": [(u, pw, n) for u, n, r, pw in _STAFF if r == "CSR"],
    "CSM": [(u, pw, n) for u, n, r, pw in _STAFF if r == "CSM"],
    "Customer": [(c["account_id"], "Utilico@123", c["name"]) for c in CUSTOMERS],
}


def verify_staff(username: str, password: str, role: str) -> dict | None:
    u = STAFF_USERS.get((username or "").strip().lower())
    if u and u["role"] == role and hmac.compare_digest(u["pw"], _h(password or "")):
        return {k: v for k, v in u.items() if k != "pw"}
    return None


def customer_is_active(customer_id: str) -> bool:
    """A customer login is valid only while ALL hold: the login<->customer link exists and is ACTIVE,
    and the customer's account still exists in CC&B (system of record). Checked on every request."""
    import portal_store
    from tools import ccb_tools
    u = portal_store.user_for_customer(customer_id)
    return bool(u and u["status"] == "ACTIVE" and ccb_tools.get_account(customer_id))


def verify_customer(login: str, password: str) -> dict | None:
    import portal_store
    u = portal_store.get_user(login)
    if not u or u["status"] != "ACTIVE" or not hmac.compare_digest(u["pw_hash"], _h(password or "")):
        return None
    if not customer_is_active(u["customer_id"]):
        return None
    return next((c for c in CUSTOMERS if c["customer_id"] == u["customer_id"]), None)
