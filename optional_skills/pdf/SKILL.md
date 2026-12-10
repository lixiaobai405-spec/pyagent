---
name: pdf
description: Use when the user asks to inspect, extract text from, merge, or split local PDFs, or create a PDF from a local document.
---

# Work with local PDFs

Use the installed PDF tools in the project's working environment. On Windows, `Get-Command pdfinfo,pdftotext,pdfunite,pdfseparate,soffice -ErrorAction SilentlyContinue` shows the available commands. Select the tool for the requested operation. If a required tool is missing, report the dependency and follow the project's installation policy.

| Task | Command with example paths |
| --- | --- |
| Inspect page count and metadata | `pdfinfo "input.pdf"` |
| Extract selectable text | `pdftotext -layout -enc UTF-8 "input.pdf" "output.txt"` |
| Merge in a specified order | `pdfunite "first.pdf" "second.pdf" "merged.pdf"` |
| Split a page range | `pdfseparate -f 2 -l 4 "input.pdf" "page-%d.pdf"` |
| Create a PDF from a supported source document | `soffice --headless --convert-to pdf --outdir "output" "source.odt"` |

Confirm that output paths are distinct from inputs and that they are available before running. Use a dedicated output directory for page extraction or conversion. For headless LibreOffice conversion, an isolated temporary profile (`-env:UserInstallation=<file URI>`) keeps the run independent of open LibreOffice windows. Check the command's exit code and inspect the output with `pdfinfo`. For a merge, compare the page count with the sum of the inputs. When text extraction is empty, check whether the PDF is scanned or protected. Use a project-approved local OCR tool for scanned pages when available, and report which pages were readable.
