# Non-Text Inputs: Materialize, Then Confirm Through a Second Channel

Loaded on demand from `verification-discipline.md`. A screenshot, image, PDF page, or audio clip is recon of state, not state. Before reasoning over one, write the load-bearing values out as text; before a value from it enters a rule, skill, config, finding, or commit, confirm it through a second channel. Re-reading the same pixels is not a second channel.

## Probe your extractors first

Availability differs by machine and container. Run the probe and keep the output beside any transcription you make:

```bash
python3 -c "import pypdf; print('pypdf ok')" 2>&1 | tail -1
python3 -c "import fitz; print('pymupdf ok')" 2>&1 | tail -1
python3 -c "from pdfminer.high_level import extract_text; print('pdfminer ok')" 2>&1 | tail -1
python3 -c "import pdfplumber; print('pdfplumber ok')" 2>&1 | tail -1
python3 -c "import faster_whisper; print('faster-whisper ok')" 2>&1 | tail -1
for t in pdftotext pdfinfo pdffonts mutool qpdf tesseract ffmpeg; do printf '%s: ' "$t"; command -v "$t" || echo absent; done
```

## PDF

The Read tool reads a short PDF whole and a longer one in page ranges (`pages`, up to 20 pages at a time; ranges are required past 10 pages). <!-- verified: code.claude.com/docs/en/tools-reference --> Treat what Read returns as channel one. Channel two, on the passage you will quote: a deterministic extractor (`pypdf` vs `pdfminer` on the same page, diffed), or the page rendered to an image and read back. Structural checks that cost nothing: page count matches the source, section headings present, first and last page non-empty. A bundled PDF-reading skill may assume poppler tools (`pdftotext`, `pdfinfo`) that the probe reports absent, and may have no fidelity step of its own — check before trusting its recipe.

## Audio

Transcribe with a fixed-seed, temperature-0 transcriber (for example `faster-whisper`), then add a proper-noun header listing the names and identifiers the model is known to mis-hear, with the corrected spelling. Any identifier that matters — a product, library, person, or version — is confirmed by the human or by a primary source before it is used; a transcript is labelled, not corrected, until then.

## Screenshots and images

Claude Code resizes and recompresses large images to fit the model's limits, and an image still larger than 500KB after that resize is re-encoded as a reduced-quality JPEG (from v2.1.196). <!-- verified: code.claude.com/docs/en/tools-reference --> Fine detail can be lost. Crop the region of interest first (ImageMagick via Bash), then write the values out as a table before interpreting them; confirm every number that will be acted on against the source it came from (a log line, a command, the original file).

## No check needed

Memes, mockups you are asked to critique, and diagrams of intent carry no value that will be written into state. Read them as pictures.
