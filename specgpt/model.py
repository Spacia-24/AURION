"""Common format shared by every parser (Excel now, PDF later)."""
from dataclasses import dataclass, field, asdict


@dataclass
class Cell:
    value: object = None          # displayed / cached value
    formula: str | None = None    # position-independent formula text
    strike: bool = False          # struck-through text often means "deleted"
    comment: str | None = None
    ref: str = ""                 # source location, e.g. "D7"
    merged: bool = False          # value inherited from a merged range

    @property
    def blank(self):
        return self.value in (None, "") and not self.formula and not self.comment


@dataclass
class Item:
    """One comparable unit: a table row, or a note line above a table."""
    kind: str                     # row | note | text | heading | toc
    loc: str                      # source location, e.g. "row 7" or "p.3"
    fields: dict                  # column id -> Cell
    label: str = ""               # shown in the report, e.g. the section title


@dataclass
class Table:
    name: str
    columns: list
    rows: list
    notes: list
    n_cells: int                  # non-blank source cells, for the coverage check


@dataclass
class Figure:
    """A drawing or picture: a rectangle on a page."""
    name: str
    page: int                     # 0-based
    bbox: tuple                   # PDF points
    words: list                   # [(text, (x0, y0, x1, y1))] from the text layer
    captioned: bool = False


@dataclass
class Document:
    path: str
    kind: str                     # "excel" | "pdf"
    tables: list
    text: list = field(default_factory=list)      # Items, in reading order
    figures: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    graphs: dict = field(default_factory=dict)    # page number (from 1) -> what the diagram extractor read there


@dataclass
class FieldChange:
    column: str
    old: object
    new: object
    kind: str                     # value | formula | format | cosmetic | renumbered
    old_ref: str = ""
    new_ref: str = ""
    spot: dict | None = None      # where it is on a drawing: {"old": [boxes], "new": [boxes]}


@dataclass
class Change:
    status: str                   # added | removed | modified | moved | renumbered | cosmetic
    scope: str                    # table | column | row | note | text | figure
    sheet: str
    label: str
    old_ref: str = ""
    new_ref: str = ""
    fields: list = field(default_factory=list)
    detail: object = None
    moved: bool = False
    image: str = ""               # before/after picture, for figures
    view: dict | None = None      # how to draw the figure again, for the app's viewer
    review: str = ""              # non-empty: the match is a guess, check it

    def to_dict(self):
        return asdict(self)
