"""Shared look & feel for the staff dashboard (Streamlit)."""
import base64
from pathlib import Path

import streamlit as st

ASSETS = Path(__file__).parent / "assets"


def img(name: str, height: int | None = None, extra: str = "") -> str:
    b64 = base64.b64encode((ASSETS / name).read_bytes()).decode()
    h = f' height="{height}"' if height else ""
    return f'<img src="data:image/svg+xml;base64,{b64}"{h} alt="Utilico" {extra}>'


CSS = """
<style>
.block-container{padding-top:1.2rem;max-width:1280px}
header[data-testid="stHeader"]{background:transparent}
/* brand bar */
.brandbar{display:flex;align-items:center;gap:14px;padding:12px 18px;margin-bottom:14px;border-radius:16px;color:#fff;
  background:linear-gradient(120deg,#0B2A5B 0%,#0B5FFF 60%,#00C2A8 130%);box-shadow:0 8px 24px rgba(11,95,255,.22)}
.brandbar .bt{font-size:1.25rem;font-weight:800;letter-spacing:-.3px;line-height:1.1}
.brandbar .bs{font-size:.78rem;opacity:.85}
.brandbar .br{margin-left:auto;display:flex;gap:10px;align-items:center;font-size:.85rem}
.pill{padding:3px 12px;border-radius:999px;font-weight:700;font-size:.75rem;background:#ffffff26;border:1px solid #ffffff55}
.pill.csm{background:#7c3aed55}.pill.csr{background:#00c2a855}
/* metrics as cards */
[data-testid="stMetric"]{background:#fff;border:1px solid #E2E8F2;border-radius:14px;padding:12px 16px;box-shadow:0 2px 10px rgba(20,33,61,.05)}
[data-testid="stMetricLabel"]{color:#5B6B85}
[data-testid="stMetricValue"]{font-weight:800;letter-spacing:-.5px}
/* cards / containers / expanders */
[data-testid="stVerticalBlockBorderWrapper"]{background:#fff;border-radius:14px}
[data-testid="stExpander"]{background:#fff;border:1px solid #E2E8F2!important;border-radius:14px}
/* buttons */
.stButton>button,.stDownloadButton>button,.stFormSubmitButton>button{border-radius:10px;font-weight:600;border:1px solid #D5DEEE}
.stButton>button[kind="primary"],.stFormSubmitButton>button[kind="primary"]{background:linear-gradient(120deg,#0B5FFF,#2f7bff);border:0;color:#fff;box-shadow:0 4px 14px rgba(11,95,255,.3)}
.stButton>button[kind="primary"]:hover{filter:brightness(1.06)}
.stButton>button:disabled{opacity:.5}
/* tabs */
button[data-baseweb="tab"]{font-weight:600;padding:10px 14px}
button[data-baseweb="tab"][aria-selected="true"]{color:#0B5FFF}
div[data-baseweb="tab-highlight"]{background:#0B5FFF;height:3px;border-radius:3px}
/* sidebar */
[data-testid="stSidebar"]{background:#fff;border-right:1px solid #E2E8F2}
[data-testid="stSidebar"] hr{margin:.8rem 0}
h1,h2,h3{letter-spacing:-.4px}
</style>
"""

LOGIN_CSS = """
<style>
.stApp{background:radial-gradient(1200px 600px at 10% -10%,#00C2A855,transparent),linear-gradient(135deg,#0B2A5B 0%,#0B5FFF 70%,#2f7bff 100%)}
[data-testid="stSidebar"]{display:none}
.st-key-loginbox{background:#fff!important;border-radius:20px!important;padding:14px 18px 8px!important;box-shadow:0 24px 60px rgba(5,20,60,.35)!important;border:0!important}
.st-key-loginbox *{color:#14213D}
.st-key-loginbox [data-testid="stCaptionContainer"]{color:#5B6B85}
.st-key-loginbox button[kind="primaryFormSubmit"],.st-key-loginbox button[kind="primary"]{color:#fff}
.st-key-loginbox button[kind="primaryFormSubmit"] *{color:#fff}
.loginfoot{color:#cfe0ff;text-align:center;font-size:.8rem;margin-top:14px}
.loginhead{text-align:center;margin:6px 0 4px}
.loginhead h2{margin:.6rem 0 .1rem}
.loginhead p{color:#5B6B85;margin:0 0 .6rem}
</style>
"""


def inject(login: bool = False):
    st.markdown(CSS + (LOGIN_CSS if login else ""), unsafe_allow_html=True)


def brand_bar(subtitle: str, name: str = "", role: str = ""):
    right = f'<span>{name}</span><span class="pill {role.lower()}">{role}</span>' if role else ""
    st.markdown(f'<div class="brandbar">{img("icon.svg", 40)}<div><div class="bt">Utilico</div>'
                f'<div class="bs">{subtitle}</div></div><div class="br">{right}</div></div>', unsafe_allow_html=True)
