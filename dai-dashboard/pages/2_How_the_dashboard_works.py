"""Renders explanations.md as a readable guide page.

The markdown file is read on every page load, so edits to explanations.md show
up after a browser refresh, with no code changes needed.
"""

import html
import re
from datetime import datetime
from pathlib import Path

import streamlit as st

DOC = Path(__file__).resolve().parent.parent / "explanations.md"

st.set_page_config(page_title="How the dashboard works", page_icon="📘", layout="wide")

# ---------------------------------------------------------------------- style

st.markdown(
    """
<style>
/* Readable line length, centred */
.block-container { max-width: 920px; padding-top: 2.5rem; }

/* Keep headings visible below the top bar when jumping via the sidebar links */
div[id^="sec-"] { scroll-margin-top: 4.5rem; }

/* Body text */
.block-container p, .block-container li { font-size: 1.02rem; line-height: 1.65; }

/* Section headings with an accent bar */
.block-container h2 {
    border-left: 5px solid #1f6feb; padding-left: .7rem; margin-top: .2rem; font-size: 1.6rem;
}
/* Sidebar table of contents: compact links without bullets */
[data-testid="stSidebar"] ul { list-style: none; padding-left: 0; }
[data-testid="stSidebar"] li { margin: .15rem 0; font-size: .92rem; line-height: 1.35; }
[data-testid="stSidebar"] li a { text-decoration: none; }
.block-container h3 { margin-top: 1.4rem; color: #1f6feb; font-size: 1.15rem; }

/* Tables: full width, zebra rows, tinted header */
.block-container table { width: 100%; border-collapse: collapse; margin: .6rem 0 1rem; font-size: .95rem; }
.block-container th {
    background: rgba(31,111,235,.10); text-align: left; padding: .55rem .7rem;
    border-bottom: 2px solid rgba(31,111,235,.35);
}
.block-container td { padding: .5rem .7rem; border-bottom: 1px solid rgba(128,128,128,.18); vertical-align: top; }
.block-container tr:nth-child(even) td { background: rgba(128,128,128,.05); }

/* Summary box */
.summary-box {
    background: linear-gradient(135deg, rgba(31,111,235,.10), rgba(31,111,235,.03));
    border: 1px solid rgba(31,111,235,.25); border-radius: 12px;
    padding: 1.2rem 1.4rem; margin: .4rem 0 1.4rem;
}
.summary-box .label {
    text-transform: uppercase; letter-spacing: .08em; font-size: .78rem;
    font-weight: 700; color: #1f6feb; margin-bottom: .4rem;
}
.summary-box p { margin: .35rem 0; }

/* Numbered "watch out" cards */
.flag-card {
    display: flex; gap: .9rem; align-items: flex-start;
    border: 1px solid rgba(210,153,34,.35); background: rgba(210,153,34,.07);
    border-radius: 10px; padding: .85rem 1rem; margin: .55rem 0;
}
.flag-num {
    flex: 0 0 2rem; height: 2rem; border-radius: 50%;
    background: #d29922; color: white; font-weight: 700;
    display: flex; align-items: center; justify-content: center;
}
.flag-body { line-height: 1.6; }

.doc-subtitle { color: rgba(128,128,128,.95); font-style: italic; margin-top: -.6rem; }
</style>
""",
    unsafe_allow_html=True,
)

# ---------------------------------------------------------------- read & parse

if not DOC.exists():
    st.error(f"Couldn't find {DOC.name} next to app.py.")
    st.stop()

text = DOC.read_text(encoding="utf-8")


def inline_md(s: str) -> str:
    """Minimal inline markdown → HTML for text placed inside custom HTML blocks."""
    s = html.escape(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)", r"<em>\1</em>", s)
    s = re.sub(r"`(.+?)`", r"<code>\1</code>", s)
    return s


def clean(block: str) -> str:
    """Drop horizontal rules; the page uses cards instead."""
    return re.sub(r"(?m)^\s*---\s*$", "", block).strip()


# Split into: title, text before the first "## ", and the "## " sections.
title_match = re.search(r"(?m)^#\s+(.+)$", text)
title = title_match.group(1).strip() if title_match else "How the dashboard works"
body = text[title_match.end():] if title_match else text

parts = re.split(r"(?m)^##\s+", body)
preamble = clean(parts[0])
sections = []
for part in parts[1:]:
    heading, _, content = part.partition("\n")
    sections.append((heading.strip(), clean(content)))

# --------------------------------------------------------------------- sidebar

st.sidebar.header("On this page")
toc = []
for i, (heading, _) in enumerate(sections):
    toc.append(f"- [{heading}](#sec-{i})")
st.sidebar.markdown("\n".join(toc))
st.sidebar.divider()
st.sidebar.download_button("Download as Markdown", text.encode("utf-8"), file_name=DOC.name,
                           mime="text/markdown")

# ----------------------------------------------------------------------- page

st.title(f"📘 {title}")
if preamble:
    # Italic one-liner under the title, e.g. "*A plain-language guide…*"
    sub = preamble.strip("*_ \n")
    st.markdown(f'<p class="doc-subtitle">{inline_md(sub)}</p>', unsafe_allow_html=True)

FLAG_ITEM = re.compile(r"(?ms)^\s*(\d+)\.\s+(.*?)(?=^\s*\d+\.\s+|\Z)")

for i, (heading, content) in enumerate(sections):
    st.markdown(f'<div id="sec-{i}"></div>', unsafe_allow_html=True)
    lower = heading.lower()

    # The opening summary gets a highlighted box.
    if i == 0 and ("paragraph" in lower or "summary" in lower or "overview" in lower):
        paras = "".join(f"<p>{inline_md(p.strip())}</p>" for p in content.split("\n\n") if p.strip())
        st.markdown(f'<div class="summary-box"><div class="label">{inline_md(heading)}</div>{paras}</div>',
                    unsafe_allow_html=True)
        continue

    with st.container(border=True):
        st.markdown(f"## {heading}")

        # A section that is mostly a numbered list of caveats → one card per item.
        intro, _, rest = content.partition("\n1. ")
        items = FLAG_ITEM.findall("1. " + rest) if rest else []
        if "flag" in lower and len(items) >= 3:
            if intro.strip():
                st.markdown(intro.strip())
            cards = "".join(
                f'<div class="flag-card"><div class="flag-num">{num}</div>'
                f'<div class="flag-body">{inline_md(" ".join(item.split()))}</div></div>'
                for num, item in items
            )
            st.markdown(cards, unsafe_allow_html=True)
        else:
            st.markdown(content)

modified = datetime.fromtimestamp(DOC.stat().st_mtime)
st.caption(f"Source: {DOC.name} · last edited {modified:%d.%m.%Y %H:%M}. "
           "Edit that file and refresh the page to update this guide.")
