"""Themed HTML for the two pages a recipient might ever see."""

_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>
<style>
body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#F6F2E9;color:#1E1D1A;
font:15px/1.55 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}}
main{{max-width:30rem;padding:2rem 1.5rem;border-top:1px solid #D9D1BF;border-bottom:1px solid #D9D1BF}}
small{{font:600 11px/1 ui-monospace,Menlo,Consolas,monospace;letter-spacing:.12em;text-transform:uppercase;color:#6B665C}}
h1{{font-size:1.45rem;line-height:1.2;margin:.6rem 0 .4rem;font-weight:650}}
p{{margin:0;color:#4A463F}}
svg{{display:block;width:96px;height:96px;margin-bottom:1rem}}
</style></head><body><main>{art}<small>{eyebrow}</small><h1>{title}</h1><p>{body}</p></main></body></html>"""

_JELLO = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120" aria-hidden="true"><style>.l{fill:none;stroke:#1E1D1A;stroke-width:3;stroke-linecap:round;stroke-linejoin:round}.p{fill:#F6F2E9}.s{fill:#EEE8DA}.g{fill:#2F5D50}.b{fill:#2B4C7E}.r{fill:#B23A2E}@media (prefers-color-scheme:dark){.l{stroke:#ECE6D8}.p{fill:#1B1A17}.s{fill:#25231F}.g{fill:#86B8A6}.b{fill:#97B0DB}.r{fill:#E57A69}}</style><path class="l s" d="M14 94h92l-8 10H22z"/><path class="l g" fill-opacity=".28" d="M24 94c0-40 8-62 36-62s36 22 36 62z"/><path class="l r" d="M36 70l40-12c6-1 9 6 4 9l-42 12z"/><path class="l p" d="M36 80h46v7H36z"/><path class="l" d="M36 70v10M34 56c3-9 9-14 17-16"/></svg>'''

GONE_PAGE = _PAGE.format(
    art=_JELLO,
    eyebrow="Memo recalled",
    title="This link has left the building.",
    body="The sender set it to self-destruct. If you still need it, reply to their email.",
)
NOT_FOUND_PAGE = _PAGE.format(
    art="",
    eyebrow="404 · Wrong floor",
    title="Nothing filed under that.",
    body="This link isn't in our records.",
)
