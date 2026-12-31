"""One piece of work in its own process, so the app stays responsive and can stop it."""
import json
import sys
import time
import traceback
from . import ingest


def main(kind, where, number, *more):
    def tell(what, **data):
        print(json.dumps({"kind": what, **data}), flush=True)
    say = lambda stage, done, total, **more: tell("progress", stage=stage, done=done, total=total, **more)
    t, out = time.time(), None
    try:
        if kind == "load":
            ingest.load(where, int(number), say)
        elif kind == "diagrams":
            out = ingest.reread(where, int(number), [int(p) for p in more[0].split(",")], say)
        else:
            ingest.compare_versions(where, int(number), say)
        tell("done", seconds=round(time.time() - t, 1), result=out)
    except (ValueError, OSError, RuntimeError) as e:
        traceback.print_exc()
        tell("error", text=str(e).replace(str(where), "").lstrip("/\\"))
    except MemoryError:
        tell("error", text="Not enough memory for these files. Close other programs and try again.")
    except Exception as e:                                 # the whole story is in log.txt of the project
        traceback.print_exc()
        tell("error", text=f"This stopped unexpectedly ({type(e).__name__}: {e}). Details are in log.txt in the project's folder")


if __name__ == "__main__":
    main(*sys.argv[1:])
