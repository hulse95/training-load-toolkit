# 0097 · A lab's report is read on this computer, and only its results are kept

**Status:** Accepted (2026-12-25). Builds on [0096](0096-lab-tests.md).

## Context
A report can hold a dozen numbers to copy into the lab test form. It is a PDF or a photo, laid out differently by every lab,
and it is a health record with the person's name on it.

## Decision
- **Read here, by what the computer has.** On a Mac, its own text recognition (Vision and PDFKit, through `osascript`), with
  nothing to install; elsewhere the `pdftotext` and `tesseract` commands, if they are there. No online service and no language
  model: neither would keep the report on this computer.
- **Only the results are kept.** The file goes into a private temporary folder that is deleted once read. What comes back is the
  values `lab_tests.csv` has a place for, each with the line it came from. Nothing is saved until the athlete has seen them in
  the form, corrected them and applied the usual preview.
- **Rules, not guesses** (`domain/lab_report.py`): a number counts with its unit, under a column that names it, or alone where only one
  thing could be meant. Otherwise the field stays blank. A blank is filled in from the report; a wrong value could be believed.
- **Read twice.** A PDF is read by its own text and by the picture of its pages; the text counts first and the picture fills in the
  rest. Values that contradict the others, such as a second threshold below the first, are left out, and the form says so.
- **Assistants have no tool for it,** as for the tests themselves.

## Consequences
- A layout the rules don't know leaves fields blank. A made-up copy of it in `tests/test_lab_report.py` is how it gets learned.
- The names looked for are English, with a few abbreviations used elsewhere (IAT, ANT).
- `osascript` starts the recognition afresh each time: a few seconds a report.
