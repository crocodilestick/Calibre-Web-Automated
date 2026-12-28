"""Inline the shared sample data, helpers and base CSS into each mockup.

    python3 frontend/design-library/stats-viz/src/build.py

Writes self-contained pages to ../built/<name>.html (open them straight in a browser).
"""
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE.parent / "built"
NAMES = ["stacks", "orrery", "lamplight", "merged"]

data = (HERE / "data.js").read_text()
common = (HERE / "common.js").read_text()
base = (HERE / "base.css").read_text()
OUT.mkdir(exist_ok=True)
for name in NAMES:
    page = (HERE / f"{name}.src.html").read_text()
    page = page.replace("/*BASE*/", base).replace("<!--LIBS-->", "<script>\n" + data + "\n" + common + "\n</script>")
    (OUT / f"{name}.html").write_text(page)
    print("built", OUT / f"{name}.html")
