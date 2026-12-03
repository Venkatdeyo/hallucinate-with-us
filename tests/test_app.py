"""Staff dashboard: login, role toggle, CSR cannot approve, CSM can once validated."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).parent.parent / "app.py")


def login(at, user, pw):
    at.text_input[0].set_value(user)
    at.text_input[1].set_value(pw)
    return at.button[0].click().run()


def labels(at): return [b.label for b in at.button]


def test_full_two_stage_flow():
    at = AppTest.from_file(APP, default_timeout=40).run()
    assert at.title[0].value.lower().endswith("staff sign in")              # login is enforced
    login(at, "csr.test", "wrong")
    assert at.error and "Wrong username" in at.error[0].value
    login(at, "csr.test", "Csr@12345")
    assert not at.exception and any("Run reconciliation" in l for l in labels(at))

    # run a conflict mock as CSR
    [b for b in at.sidebar.button if "Run reconciliation" in b.label][0].click().run()
    assert not at.exception, at.exception
    ls = labels(at)
    assert "✅ Validate & send to CSM" in ls
    assert "Submit decision" not in ls and not any("Approve" in l for l in ls)   # no CSM button in CSR view
    for cb in at.checkbox: cb.check()
    at.run()
    [b for b in at.button if b.label == "✅ Validate & send to CSM"][0].click().run()
    assert not at.exception
    assert "Submit decision" not in labels(at)                       # still no approval control for CSR

    # toggle to CSM -> must log in again, CSR credentials rejected
    at.sidebar.radio(key="view_radio").set_value("CSM").run()
    assert at.title[0].value.lower().endswith("staff sign in")
    login(at, "csr.test", "Csr@12345")
    assert at.error and "CSM view" in at.error[0].value
    login(at, "csm.test", "Csm@12345")
    assert not at.exception
    # open the validated case from the CSM queue and approve
    [b for b in at.button if b.label == "Open"][0].click().run()
    submit = [b for b in at.button if b.label == "Submit decision"][0]
    assert not submit.disabled
    submit.click().run()
    assert not at.exception
    assert any("Complete" in str(m.value) for m in at.metric)
