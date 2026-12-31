import argparse
import sys
import time
from collections import Counter
from . import __version__
from .diff import compare
from .report import write_excel, write_json


def main():
    p = argparse.ArgumentParser(prog="aurion", description="Compare two versions of a spec (PDF or Excel)")
    p.add_argument("old", nargs="?", help="leave both files out to open the app")
    p.add_argument("new", nargs="?")
    p.add_argument("-o", "--out", default="spec_diff", help="output name, without extension")
    p.add_argument("--version", action="version", version=f"AURION {__version__}")
    p.add_argument("--port", type=int, default=8765, help="port for the app")
    p.add_argument("--no-browser", action="store_true", help="print the link, don't open it")
    a = p.parse_args()
    if a.old is None:
        from .app import serve
        return serve(a.port, not a.no_browser)
    if a.new is None:
        p.error("give two files to compare, or none to open the app")
    t = time.time()
    try:
        changes, info, warnings = compare(a.old, a.new, a.out + "_figures")
    except (ValueError, OSError, RuntimeError) as e:
        sys.exit(f"Error: {e}")
    write_json(a.out + ".json", changes, info, warnings)
    write_excel(a.out + ".xlsx", changes, info, warnings)
    print(dict(Counter(c.status for c in changes)) or "No differences")
    for w in warnings:
        print("Warning:", w)
    print(f"Done in {time.time() - t:.0f} s: {a.out}.xlsx")


if __name__ == "__main__":                 # needed: worker processes re-import this file
    main()
