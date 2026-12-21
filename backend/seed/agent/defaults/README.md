# Default agent knowledge

Files here are the reference texts an organization's owner can add to its SEED Agent from **Organizations > Agent Documents**
(**Add documents**, under "Default documents"). Each organization gets its own copy of the text in its own tables; nothing is
shared between organizations. The ESTCP TKBL measure catalog needs no file: it is read from the `tkbl` Python package.

## `nys-trm-v13.txt.gz`

The text of the New York State Technical Resource Manual, version 13 (New York State Department of Public Service,
<https://dps.ny.gov/technical-resource-manual-trm>), taken from the 1,167-page PDF distributed with the
[seed-agent](https://github.com/SEED-platform/seed-agent) project. Whitespace is collapsed per page and every page starts with
a `\f[page N]` marker, so answers can cite pages. Stored gzipped (about 0.5 MB, against 13.7 MB for the PDF).

Regenerate it from a PDF with:

```python
import gzip
from pypdf import PdfReader

parts = [
    f"\f[page {number}]\n{' '.join((page.extract_text() or '').split())}\n"
    for number, page in enumerate(PdfReader("nys-trm-v13.pdf").pages, 1)
]
with gzip.GzipFile("nys-trm-v13.txt.gz", "wb", compresslevel=9, mtime=0) as handle:
    handle.write("".join(parts).encode("utf-8"))
```

More defaults (your own TRMs) can be offered without changing SEED: put `.pdf`, `.txt`, `.md`, `.json`, or `.csv`
files in the directory named by `SEED_AGENT_DEFAULT_KNOWLEDGE_DIR`.
