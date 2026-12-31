import argparse
import sys
import pymupdf as fitz
from .pipeline import extract_file, parse_pages


def ask_pages(count):
    print(f"This file has {count} pages.")
    while True:
        try:
            return parse_pages(input("Press Enter for all pages, or type page numbers (for example 3 or 2,5-7): "), count)
        except ValueError as e:
            print(e)


def main():
    a = argparse.ArgumentParser(prog="diagram_extractor", description="Extract blocks and connections from diagram pages")
    a.add_argument("input", nargs="?", help="PDF, PNG, JPG or SVG")
    a.add_argument("-o", "--out", default="result")
    a.add_argument("-p", "--pages", help="all, or page numbers such as 3 or 2,5-7; asked for if left out")
    a.add_argument("--tile", type=int, default=4096, help="tile size in px; affects memory only, not the result")
    a.add_argument("--force-raster", action="store_true", help="ignore vector data and read pixels")
    o = a.parse_args()
    if o.input is None:
        raise SystemExit("Give a file to read. The window is part of AURION: python -m aurion")
    with fitz.open(o.input) as doc:
        count = len(doc)
    if o.pages is not None:
        try:
            pages = parse_pages(o.pages, count)
        except ValueError as e:
            a.error(str(e))
    elif count > 1 and sys.stdin.isatty():
        pages = ask_pages(count)
    else:
        pages = None
    r = extract_file(o.input, o.out, o.tile, o.force_raster, pages=pages)
    for g in r["pages"]:
        kinds = {}
        for i in g["issues"]:
            kinds[i["type"]] = kinds.get(i["type"], 0) + 1
        tilt = f", straightened {g['straightened_deg']} deg" if g["straightened_deg"] else ""
        print(f"page {g['page']} [{g['mode']}{tilt}] {g['seconds']}s: {len(g['blocks'])} blocks, {len(g['nets'])} nets, issues: {kinds or 'none'}; {', '.join(g['kinds'])}")
    c = r["connections"]
    print(f"{len(c)} connections, {sum(e['status'] == 'ok' for e in c)} ok, {sum(e['status'] != 'ok' for e in c)} to review")
    print(f"written to {o.out}: connections.csv (by signal), blocks.csv (by block), graph.json, overlay.pdf" +
          (", tables.csv" if any(g.get("tables") for g in r["pages"]) else "") + (", text.txt" if any(g.get("text") for g in r["pages"]) else ""))


if __name__ == "__main__":
    main()
