# AURION: developer guide

Read this before changing anything. `README.md` is for users; this file is for whoever works on the code.

## 1. What this is

AURION is a local tool for hardware engineers who work with SoC specs (clock trees, block diagrams, register tables).
It does four jobs in one browser window:

1. **Extract**: reads PDF, Excel and picture files into a database, including which signal goes from which block and
   port to which block and port in the diagrams.
2. **Compare**: finds every difference between two versions of a spec: text, table rows, wires.
3. **Store**: keeps all versions, diagrams and comparisons of a project in one SQLite database.
4. **Answer**: an LLM (Gemini or NVIDIA) answers questions by looking things up in that database, with citations.

**Names:** the whole tool is AURION; SpecGPT is only its AI tab. The Python package is still called `specgpt` and the data
folder `~/.specgpt`, so that existing projects keep working. `aurion.py` starts it. The visible name is `BRAND` in
`web/brand.js`. AURION is also the name of an earlier, separate TI tool: do not mix up the two.

It was made by joining two earlier tools: SpecGPT (comparison, web app) and Diagram Extractor (diagram reading, tkinter
window). The tkinter window is gone; its features are the Diagrams tab.

**The central idea:** the LLM never gets the whole spec. It gets a question and ten lookup tools. Plain code does the
searching, counting and signal tracing. The LLM only decides what to look up and explains the result.

## 2. Decisions already made (do not reverse without asking Mahesh)

- One database per **project**, not per file or per user. A project holds many specs, a spec holds many versions.
- PDF is compared with PDF, Excel with Excel. Never mixed.
- **No LLM decides whether something changed.** The comparison is deterministic code.
- Nothing is hardcoded for one document: no list of known block names, signal names or page sizes. Distances are
  relative to the letter size of the drawing. Pages can be 20,000 px tall.
- A signal running from the top to the bottom of a tall page must not be lost to tiling.
- The LLM is reached through an API. The key lives only in `config.json`.
- One unified GUI with every feature of both earlier tools (list in section 8).
- The app listens on 127.0.0.1 only and needs the key in the opening link.

## 3. Rules for working here

- Explain the approach briefly before a larger change, then build it in small modules, each with a test.
- Run the fast tests after every change, the full set before calling something finished (section 9).
- Never put an API key, or text from a confidential spec, in code, tests, logs or commits. Make test documents with the
  generators in `tests/` and `testpack/`.
- On the free tier of Gemini, Google may use what is sent to improve its products. Keep the warning in the Ask tab.
- Report results as measured. If something was not tested, say so.
- Few dependencies: the server is the Python standard library, the front end is plain JavaScript without a build step.
  Ask before adding a framework.
- Python 3.10 or newer; must run on Windows, Linux and macOS. The user works on Windows.

## 4. How data flows

```
file ──> ingest.prepare   picture -> PDF, turned pages set upright
     ──> pdf_parser / excel_parser      text, headings, ruled tables, figures, sheets  -> model.Document
     ──> diagram_extractor              pages with drawings, and pages without a text layer
     ──> ingest.load                    rows in SQLite + full-text index

two versions ──> diff.compare_documents
                   align.py      matches tables, columns, rows, sentences
                   figures.py    matches drawings, finds changed areas
                   wiring.py     extractor graph -> netlist.Netlist, for vector drawings
                   raster.py     picture-only drawings
             ──> ingest.save_result     comparisons + changes in SQLite

question ──> chat.ask (thread) ──> chat.answer ──> gemini.Gemini or nvidia.Nvidia
                 loop: model asks for a tool ──> chat.Tools runs it on SQLite ──> result back to the model
             ──> answer; every citation is checked against what the tools returned
```

## 5. Files

### `specgpt/`: the app

| File | Job |
|---|---|
| `store.py` | Database schema (top of file), projects, deleting, recognising a new version by file name (`guess`), `key()` makes CLK_IN = clk_in = CLKIN |
| `ingest.py` | `load` (file -> database), `reread` ("Find connections"), `compare_versions`, `_related` (is this file filed under the right spec?) |
| `job.py` | Runs one job in its own process and prints progress as JSON lines |
| `app.py` | HTTP server, job queue (one worker, in order), pictures, exports. Routes: `route`, `project`, `one_version`, `one_comparison`, `chats` |
| `chat.py` | Config, system prompt, tool descriptions (`TOOLS`), tool code (`class Tools`), the question loop |
| `gemini.py` | Gemini REST client without an extra package: streaming, thought signatures, waiting for limits, moving to the next model |
| `nvidia.py` | NVIDIA client (build.nvidia.com, OpenAI style). Its key is `nvidia_api_key` and is never sent to another provider |
| `wiring.py` | Turns the extractor's page graph into the form the comparison uses |
| `pdf_parser.py`, `excel_parser.py`, `model.py` | Files into the common `Document` form |
| `align.py`, `diff.py`, `figures.py`, `netlist.py`, `raster.py`, `report.py` | The comparison and its Excel/JSON report |
| `web/brand.js` | Name, icons, the four animations (`SCENES`, 8 s on one clock, timed by classes t1..t7 and d2..d4 in `app.css`), texts of the parts (`MODULES`), guide strip, theme, project search |
| `web/overview.js` | Start page and Overview tab |
| `web/core.js` | `el()` builds elements, `api()`, file picking, downloads, small dialogs |
| `web/main.js` | Frame and tabs, Library, Contents, start and progress of a comparison, SpecGPT chat, Markdown and citations |
| `web/diagrams.js` | `PageView` (pan, zoom, sharp redraw, hit test) and the Diagrams tab |
| `web/results.js` | Result of a comparison and `Viewer` (overlay, side by side) |

### `diagram_extractor/`: the diagram reader

A package of its own that knows nothing about the app. Entry point `pipeline._extract(page)`; `link.connections(graphs)`
joins pages; `link.by_block` lists per block. `graph.py` is the core: blocks, nets, ports. `vector.py` reads vector PDFs,
`raster.py`, `outlines.py`, `survey.py`, `smallprint.py`, `names.py` read scans. `gates.py` tells muxes and gates by shape.
Change it only with the test pack at hand: small changes easily break other drawing styles.

### Data

`~/.specgpt/projects/<id>/` (move with `SPECGPT_HOME`): `project.json`, `project.db`, `files/V<n>/`, `C<n>/` (pictures
and cache of a comparison), `exports/`, `log.txt`.

## 6. Database

| Table | Holds |
|---|---|
| `specs`, `versions` | A spec and its versions; `versions.doc` is the parsed document (zlib JSON) so a comparison need not parse again |
| `pages` | Per PDF page: layout text, what it holds, the raw extractor graph, path of a straightened copy |
| `texts` | Headings, sentences, captions, notes, figure labels |
| `tables`, `table_rows` | `cells` is a JSON object `{column: value}` |
| `blocks`, `connections` | From diagrams. `status` is `ok` or `review`, `reason` says why |
| `diagrams` | The same result as one JSON for the Diagrams tab |
| `comparisons`, `changes` | Result, review marks and notes; `changes` is one line per change for search and questions |
| `chats`, `messages` | Questions and answers. Not readable by the LLM's SQL tool |
| `search` | FTS5 index over all of it, with the citation of each entry |

If you change the schema: `CREATE TABLE IF NOT EXISTS` does not alter databases that exist. Add the change to `store.tidy`,
which runs for every project at start (see the column `model` there), and test it with an older database.

**Citations** are the glue between database, LLM and window. Exactly these forms:
`[V2 p.14]` page, `[V3 Clocks row 7]` Excel row, `[C1 #12]` change. Regex `CITE` in `chat.py`, `cite()` and `markdown()` in
`web/main.js`. Change all of them together.

## 7. The question loop

- Tools: `list_specs`, `search`, `read_pages`, `list_tables`, `read_table`, `find_block`, `trace`, `list_changes`,
  `query_database` (the LLM writes a SELECT; an SQLite authorizer allows reading only), `view_page` (picture; only if
  `send_page_images` is true, and with Gemini only for gemini-3 models).
- Limits: `ROUNDS` = 24 rounds of tools per question, `ROOM` = 14,000 characters per tool result.
- **To add a tool:** a method on `Tools`, an entry in `TOOLS`, a line in `step_text`, a sentence in `SYSTEM` if the model
  needs to know when to use it, and a test. Put the citation in every line it returns. Raise `ValueError` with a helpful
  text for wrong input: the model reads it and tries again.
- **To add a provider:** a class with `ask(history, question)`, `step(use_tools, on_text, stopped, note)` returning
  `(text, [(id, tool, arguments)], why)`, and `give(results)`. See `Gemini` and `Nvidia`.
- Between questions only plain text of earlier turns is sent. Within one question the messages only grow: both APIs check
  that thought signatures come back unchanged.
- Gemini needs the `id` of each function
  call in its response and rejects a function declaration with empty `properties`.
- Gemini `auto` tries the list `MODELS` in `gemini.py`, best first, and moves on when the free tier does not offer a model or
  its daily limit is reached. Google changes this list often; check it when models fail with 404.

`config.json`: `provider`, `api_key`, `model`, `effort`, `send_page_images`, `base_url`. Read again for every question.

## 8. Features that must keep working

**Start and Overview:** create a project, sample project, four steps that tick themselves off, search over the project (Ctrl+K)
that lands on the highlighted place, guide strip per part (first visit, then behind ?), light and dark.

**Library:** add several files at once, drop anywhere, guess spec and version label, automatic comparison with the version
before, progress and Stop, warnings about files filed under the wrong spec, rename, download, delete, Contents view with
search.

**Diagrams** (from Diagram Extractor): read this page / all pages / chosen pages (`5,17,84-86`), progress and Stop, page
turning and jump, zoom, fit, pan, show or hide what was found, colours for block, wire, wire to check, selected; tables
Connections and Blocks with search, "Only those to check" and sorting; click in the drawing selects the row and the other way
round; explanation of a connection and why it needs checking; save as zip (connections.csv, blocks.csv, graph.json,
overlay.pdf, tables.csv, text.txt); open the export folder; keyboard shortcuts; "What feeds this" / "What it feeds" with the path on every page; draggable divider.

**Compare** (from SpecGPT): old and new sheet with files or stored versions, swap, animation with stages, Cancel; results with
summary line, one line per wire or block, revision and title-block changes last, filters per kind of change, search, hide reviewed; overlay and side by side, zoom, jump to the changed place, source block
marked; reviewed, flag, note, saved at once; Excel export with the notes; keyboard J K N P R O 0 /.

**SpecGPT:** chats per project, the model that answered, sources that open zoomed on the named blocks, live steps, Stop, citations that open the page, row or change, "not verified" on places that were
not looked up, copy, question kept when a call fails.

**Command line:** `python -m specgpt old new -o out`, `python -m diagram_extractor file -o out -p 2,5-7`.

## 9. Tests

```
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q tests/test_app.py tests/test_gemini.py tests/test_nvidia.py  about 50 s: app, LLM clients
python -m pytest -q tests/compare tests/test_wiring_pack.py                      about 1.5 min: comparison
python -m pytest -q tests/extractor                                              about 10 min: diagram reader
python -m testpack.run -o pack --kinds vector                                    scores the reader against answer keys
```

- `Fake` in `tests/test_gemini.py` and `tests/test_nvidia.py` stand in for the APIs and check the requests strictly.
- Known failure, also in the original code: `tests/extractor/test_small.py::test_small_picture[25-96-75]` (a small blurry
  picture). Everything else passes.
- Tesseract is optional; tests that need it are skipped without it.
- The front end has no automatic tests in the project. After a change, run `node --check` on the file and click through the
  tab in a browser.
- `samples/` holds a v1/v2 pair and `QUESTIONS.md` with ten checked answers: use it to judge the Ask tab with a real key.

Measured so far: vector drawings of the test pack 317 of 317 connections right; scans at 200 dpi about 80 %. A 306-page PDF
loads in about 30 s, and comparing it with itself gives no change. On the sample pair all 14 planted changes are found.

## 10. Not done or not proven

1. **Never run with a real API key.** Both clients were tested only against the stand-ins. First job: run the sample
   questions with a real key and fix what fails.
2. Not tried on Windows, nor on real company specs.
3. PDF tables without ruled lines are not stored as rows; the LLM can only read them as page text.
4. Search is by words, not by meaning. "Input oscillator" does not find "reference clock". The most likely cause of missed
   answers. Options: synonyms in the prompt, a project word list, or local embeddings.
5. `trace` passes through each block from all inputs to all outputs. It does not know mux settings, and it joins blocks with the
   same name on different pages by assumption.
6. The free models of NVIDIA change often.
7. Excel: one table per sheet, no `.xls`.
8. One user on one computer. No accounts, no shared server.

## 11. Pitfalls met before

- `follow()` in `web/diagrams.js` uses the same rule for wires without arrowheads as `Tools._way` in `chat.py`. Change both.
- `drawing()` in `brand.js` is the only place that sets HTML from a string, for fixed drawings only.
- Colours come from the variables at the top of `app.css`; check every change in light and dark.
- In `core.js`, `el()` skips `false` and sets `aria-*` to the text "true". Spec text must never go in as HTML; use `el()`.
- MuPDF is not thread safe: open and render only while holding `DRAW` in `app.py`.
- Reading and comparing run in a separate process, so they share nothing with the server except the database and files.
- On a wire without arrowheads, two inputs that share it do not feed each other. `wiring.to_netlist` and `Tools._way` handle
  this by the side of the block on which the pin sits. Keep them in step.
- Coordinates in the graph belong to the straightened page (`pages.sheet`) when a scan was tilted, not to the original.
- The comparison must read both versions of a drawing with the same reader, or reading differences look like changes
  (`figures._read_both`).
- `.gitignore` lists `config.json` because it will hold a key.
