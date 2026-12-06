"""Build print-ready HTML from the editable final report for browser PDF export."""
import argparse
from html import escape
import re
import sys
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parents[1]

CSS = """
@page {
  size: A4;
  margin: 18mm 20mm 18mm;
  @top-left { content: "CSCI 8980"; font: 8pt Calibri; color: #435369; }
  @top-right { content: "EDGE AND CLOUD INFERENCE"; font: 8pt Calibri; color: #435369; }
  @bottom-right { content: counter(page); font: 8pt Calibri; color: #435369; }
}
* { box-sizing: border-box; }
body { margin: 0; font: 10.75pt/1.31 Cambria, Georgia, serif; color: #172132;
       font-variant-ligatures: none; }
h1, h2, h3, table, figcaption { font-family: Calibri, Arial, sans-serif; }
h1 { font-size: 29pt; line-height: 1.02; margin: 5mm 0 3mm; color: #122841; }
h1 + p { font: 11pt Calibri, sans-serif; color: #435369; padding-bottom: 5mm;
         border-bottom: 2px solid #294865; margin-bottom: 6mm; }
h2 { font-size: 17pt; color: #122841; border-bottom: 1px solid #c0cfdd;
     padding-bottom: 1.3mm; margin: 6mm 0 2.5mm; break-after: avoid; }
h3 { font-size: 12pt; color: #164963; margin: 4.3mm 0 1.5mm; break-after: avoid; }
p { margin: 0 0 2.7mm; orphans: 3; widows: 3; }
hr { border: 0; margin: 2mm 0 0; }
a { color: #155579; text-decoration-thickness: .5px; text-underline-offset: 2px; }
table { border-collapse: collapse; width: 100%; margin: 2mm 0 4mm;
        font-size: 9.8pt; line-height: 1.18; font-variant-numeric: tabular-nums; }
.table-block { break-inside: avoid; margin: 2mm 0 4mm; }
.table-block table { margin: 0 0 1.4mm; }
.table-caption { margin: 0; font: italic 9.1pt/1.24 Calibri, Arial, sans-serif; color: #334960; }
thead { display: table-header-group; }
th, td { padding: 1.5mm 1.7mm; vertical-align: top; }
th { background: #e8eff5; color: #142d46; text-align: left; border-bottom: 1.5px solid #8ca6bb; }
td { border-bottom: 1px solid #dbe3eb; }
tr { break-inside: avoid; }
tbody tr:nth-child(even) { background: #f5f8fb; }
figure { margin: 3mm 0 5mm; break-inside: avoid; text-align: center; }
figure img { width: auto; max-width: 100%; max-height: 92mm; object-fit: contain; }
figcaption { text-align: left; font-size: 9.1pt; line-height: 1.24; color: #334960; margin: 1mm 0 0; }
.equation { background: #f3f7fa; border-left: 2px solid #7194ad; padding: 1.4mm 2.6mm;
            margin: 2mm 0; break-inside: avoid; }
math { font-family: "Cambria Math", serif; }
li { margin-bottom: 1.35mm; orphans: 2; widows: 2; break-inside: avoid; }
ol, ul { margin: 1.5mm 0 2.5mm; padding-left: 6mm; }
@media screen { body { max-width: 170mm; margin: 18mm auto; } }
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    source = (ROOT / "FINAL_REPORT.md").read_text(encoding="utf-8")
    title = escape(source.splitlines()[0].removeprefix("# "))
    if re.search(r"(?<!\\)\$[^$\n]+\$", source):
        vendor = ROOT / "tmp/pdfs/vendor"
        if vendor.is_dir():
            sys.path.insert(0, str(vendor))
        from latex2mathml.converter import convert

        source = re.sub(r"\$\$([^\n]+?)\$\$",
                        lambda m: '<div class="equation">' + convert(m[1], display="block") + "</div>", source)
        source = re.sub(r"(?<!\\)\$([^$\n]+)\$", lambda m: convert(m[1]), source)
    content = markdown.markdown(source, extensions=["tables", "attr_list"])
    content = re.sub(
        r"<p>(<img [^>]+/>)[ \n]*</p>\s*<p><em>(Figure .+?)</em></p>",
        r"<figure>\1<figcaption>\2</figcaption></figure>", content, flags=re.DOTALL,
    )
    content = re.sub(
        r"(<table>.*?</table>)\s*<p><em>(Table \d+\..*?)</em></p>",
        r'<div class="table-block">\1<p class="table-caption">\2</p></div>',
        content, flags=re.DOTALL,
    )
    base = ROOT.as_uri() + "/"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f'<base href="{base}"><title>{title}</title>'
        f'<style>{CSS}</style></head><body>{content}</body></html>',
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
