import os

__version__ = "2.0.0"
_tess = r"C:\Program Files\Tesseract-OCR"
if os.name == "nt" and os.path.isdir(_tess) and _tess not in os.environ["PATH"]:
    os.environ["PATH"] += os.pathsep + _tess              # the Windows installer doesn't add it
