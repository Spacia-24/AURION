# AURION

This tool is used for extracting and parsing the contents from pdf and Excel files (aimed for hardware specification files) and an AI support is there for the user query. 
Functionalities:
1. Can extract the connectivity information from the block diagrams.
2. Database support to store the information for later access.
3. Can visualise the wirings and connections across the page.(Overlay functionality)
4. Can compare two different versions of specification files. Supports both .pdf and .xl formats.
5. User can configure their own api key for the API call. Currently supports the Gemini and Nvidia Api keys. (Need to configure it in Config.json)
6. Cache support to store the past searches and extractions.
7. User can add many related spec to one unified project.


One window for hardware specs: read them into a database, look at the diagrams, compare versions, and ask questions.

| Part | What it does |
|---|---|
| **Overview** | Where the project stands, what to do next, search over everything |
| **Library** | Specs and their versions; add PDF, Excel or picture files; see what was read |
| **Diagram Extractor** | Which signal goes from which block and port to which block and port; follow a signal to its source |
| **Comparator** | Every difference between two versions, with review marks, notes and an Excel report |
| **SpecGPT** | The AI part: ask in plain words, each fact links to its place in the spec |

New here? Press "Try it with a sample" on the start page. The ? button explains each part.

## Start

Needs Python 3.10 or newer.

- Windows: double-click `start.bat`
- Linux, macOS: `./start.sh`
- By hand: `pip install -r requirements.txt`, then `python -m aurion`

The app opens in your browser and listens on your own computer only. Install `tesseract` if you compare diagrams that
are only pictures (optional).

## The API key

Open `config.json` and put your API key between the quotes of `api_key`. It is set up for Gemini, which has a free tier.

| Field | Meaning |
|---|---|
| `provider` | `gemini` or `nvidia` |
| `api_key` | Your key. If it is empty, the environment variable `GEMINI_API_KEY` is used |
| `nvidia_api_key` | Your key from build.nvidia.com (`nvapi-...`), used with `"provider": "nvidia"`. If it is empty, `NVIDIA_API_KEY` is used |
| `model` | `auto` takes the best model. With Gemini it moves on to the next one when the free tier does not offer a model or its limit for the day is reached. Or give a name, such as `gemini-3.5-flash` |
| `effort` | `low`, `medium` or `high`: how long the model thinks. Empty: its own default |
| `send_page_images` | `true` lets the model look at pages as pictures. `false` sends text only |
| `base_url` | Empty for the normal API. An address here sends all calls there instead, such as a company gateway |

A model on your own computer with Ollama (not tested): `"provider": "nvidia", "nvidia_api_key": "ollama", "model": "qwen3-coder",
"base_url": "http://localhost:11434/v1"`. Raise the context length in Ollama to 32k or more.

The file is read again for every question, so no restart is needed. Everything except SpecGPT works without a key.
`config.json` is in `.gitignore`: do not share it once it holds a key.

**What leaves your computer:** only when you ask a question, and only the question, the earlier messages of that chat,
and the parts of the specs that the model looks up for it (with page pictures if allowed). **On the free tier of Gemini,
Google may use all of that to improve its products. Do not use it with confidential specs.**

## How it is organised

A project is one database. In it, a spec has versions. A new version is recognised by its name and compared with the one
before it. A source marked "not verified" names a place that was not looked up for the answer: check it yourself.

Projects are kept in `~/.specgpt/projects` (set `SPECGPT_HOME` to move them). Projects of the earlier SpecGPT 1.x open as they are. Comparisons made with SpecGPT 0.x
stay in `~/.specgpt/runs`; compare those files again here to have them in a project.

### Keys

- Everywhere in a project: Ctrl+K searches all specs, diagrams and changes.
- Diagrams: PageUp/PageDown or left/right turn pages, Ctrl+wheel zooms, Ctrl+F searches, Ctrl+S saves, Ctrl+O opens a
  file, Esc clears the selection.
- Compare: up/down or J/K next change, N/P next line on a diagram, R reviewed, O overlay or side by side, 0 fit, / find.

## Without the window

    python -m aurion old.pdf new.pdf -o result          comparison: result.xlsx, result.json, pictures
    python -m diagram_extractor spec.pdf -o result       diagrams: connections.csv, blocks.csv, graph.json, overlay.pdf ...

## Inside

| File | Job |
|---|---|
| `specgpt/store.py` | The database, projects, recognising a new version |
| `specgpt/ingest.py`, `job.py` | Reading a file into the database, storing comparisons; each job in its own process |
| `specgpt/chat.py` | Questions: the tools the model may use on the database, all read-only |
| `specgpt/gemini.py`, `nvidia.py` | The Gemini API, the NVIDIA API |
| `specgpt/app.py`, `web/` | The local server and the window |
| `specgpt/pdf_parser.py`, `excel_parser.py` | Text, headings, ruled tables, sheets |
| `specgpt/align.py`, `diff.py`, `figures.py`, `netlist.py`, `raster.py` | The comparison. No LLM decides whether something changed |
| `specgpt/wiring.py` | Gives the comparison what the diagram extractor read |
| `diagram_extractor/` | Diagrams, scans, connections across pages. Project words for bad scans go into `words.txt` |

The tables of the database are listed at the top of `store.py`.

## Limits

- PDF tables without ruled lines are not stored as rows. The model can still read them from the page text.
- Scanned pages: names come from OCR, so letters such as O/0 and I/1 can be wrong. Use the original PDF if there is one.
- Connections marked "to check" may be misread. The model is told which ones they are.
- Diagrams that are only pictures are compared by their pixels and OCR, as in the earlier SpecGPT.
- Excel: one table per sheet; `.xls` is not supported.

## Tests

    pip install -r requirements-dev.txt
    python -m pytest -q                      everything, about 15 minutes
    python -m pytest -q tests/test_app.py    the app, with stand-ins for both APIs
