"""The text of a PDF or a picture, read on this computer (ADR 0097): nothing is sent anywhere or kept.

On a Mac: its own text recognition (Vision, PDFKit), through osascript, with nothing to install. Elsewhere: the pdftotext and
tesseract commands, if they are there. The bytes come from a file someone picked, so what they are is decided by how they
begin, never by a name; they go to a private temporary folder, under a name of ours, which is deleted straight after."""
import json, os, shutil, subprocess, sys, tempfile

from trainingload.platform import files
from trainingload.platform.errors import DataError, ToolkitError

MAX_PAGES = 20
SECONDS = 120
KINDS = ((b'%PDF-', '.pdf'), (b'\x89PNG\r\n\x1a\n', '.png'), (b'\xff\xd8\xff', '.jpg'), (b'II*\x00', '.tif'), (b'MM\x00*', '.tif'))
HEIC = (b'heic', b'heix', b'mif1', b'msf1', b'hevc')
# each page: the PDF's own text, and the words recognised in its picture with where they are (from the bottom left, 0 to 1)
SCRIPT = '''ObjC.import('Vision'); ObjC.import('PDFKit'); ObjC.import('AppKit');
function words(handler) {
  const req = $.VNRecognizeTextRequest.alloc.init; req.recognitionLevel = 0; req.usesLanguageCorrection = false;
  if (!handler.performRequestsError($([req]), null)) return null;
  const out = [], rs = req.results;
  for (let i = 0; i < rs.count; i++) { const o = rs.objectAtIndex(i), b = o.boundingBox;
    out.push([ObjC.unwrap(o.topCandidates(1).objectAtIndex(0).string), b.origin.x, b.origin.y, b.size.height]); }
  return out;
}
function run(argv) {
  const url = $.NSURL.fileURLWithPath(argv[0]), most = Number(argv[1]);
  if (!argv[0].endsWith('.pdf')) return JSON.stringify({ pages: [{ text: '', words: words($.VNImageRequestHandler.alloc.initWithURLOptions(url, $({}))) }] });
  const doc = $.PDFDocument.alloc.initWithURL(url);
  if (doc.isNil()) return JSON.stringify({ error: 'damaged' });
  if (doc.isLocked) return JSON.stringify({ error: 'locked' });
  const pages = [];
  for (let i = 0; i < Math.min(doc.pageCount, most); i++) {
    const page = doc.pageAtIndex(i), size = page.boundsForBox(0).size, k = 2200 / Math.max(size.width, size.height, 1);
    const tiff = page.thumbnailOfSizeForBox($.NSMakeSize(size.width * k, size.height * k), 0).TIFFRepresentation;
    pages.push({ text: ObjC.unwrap(page.string) || '', words: words($.VNImageRequestHandler.alloc.initWithDataOptions(tiff, $({}))) });
  }
  return JSON.stringify({ pages, more: Math.max(0, doc.pageCount - most) });
}'''


def kind(data):
    """The file's extension by how it begins, or None: not one this reads."""
    if data[4:8] == b'ftyp' and data[8:12] in HEIC:
        return '.heic'
    return next((ext for start, ext in KINDS if data.startswith(start)), None)


def read(data, name='The file'):
    """[the text of the file, read one way, then another]: each the lines of all its pages. A PDF has its own text and what
    its pictures say, in that order; a photo only the second."""
    ext = kind(data)
    if not ext:
        raise DataError(f"{name}: expected a PDF or a picture (JPEG, PNG, HEIC or TIFF).", code='invalid_data')
    with tempfile.TemporaryDirectory(prefix='trainingload-report-') as tmp:   # mkdtemp: only this account can open it
        path = os.path.join(tmp, 'report' + ext)
        with files.atomic_write(path, 'wb') as f:
            f.write(data)
        try:
            pages = _mac(path, name) if sys.platform == 'darwin' else _commands(path, ext, name)
        except subprocess.TimeoutExpired:
            raise DataError(f'{name} took more than {SECONDS} seconds to read. Try only the pages with the results.') from None
    ways = [[ln for text, _ in pages for ln in _lines(text)], [ln for _, words in pages for ln in rows(words)]]
    return [w for w in ways if w]


def _mac(path, name):
    r = subprocess.run(['/usr/bin/osascript', '-l', 'JavaScript', '-', path, str(MAX_PAGES)], input=SCRIPT, capture_output=True, text=True,
                       timeout=SECONDS, check=False)
    try:
        got = json.loads(r.stdout)
    except ValueError:
        raise ToolkitError(f"{name}: this Mac's text recognition didn't answer. Fill in the results by hand instead.") from None
    if got.get('error'):
        raise DataError(f'{name} needs a password. Save a copy without one.' if got['error'] == 'locked' else f"{name}: the PDF can't be read. It may be damaged.")
    if got.get('more'):
        raise _too_long(name)
    return [(p['text'], p['words'] or []) for p in got['pages']]


def _too_long(name):
    """Not read in part without a word: the results may be on the last page."""
    return DataError(f'{name} has more than {MAX_PAGES} pages, the most that can be read. Save the ones with the results as a PDF of their own.')


def _commands(path, ext, name):
    tool = 'pdftotext' if ext == '.pdf' else 'tesseract'
    found = shutil.which(tool)
    if not found:
        raise ToolkitError(f'Reading {"a PDF" if ext == ".pdf" else "a picture"} on this computer needs the {tool} command '
                           f'({"poppler-utils" if ext == ".pdf" else "tesseract-ocr"} on most Linux systems). Or fill in the results by hand.')
    args = [found, '-layout', '-l', str(MAX_PAGES + 1), path, '-'] if ext == '.pdf' else [found, path, '-', '--psm', '6']
    r = subprocess.run(args, capture_output=True, text=True, errors='replace', timeout=SECONDS, check=False)
    if ext == '.pdf' and r.stdout.count('\f') > MAX_PAGES:   # pdftotext ends each page with one
        raise _too_long(name)
    return [(r.stdout, [])]


def _lines(text):
    return [ln for raw in text.replace('\f', '\n').splitlines() if (ln := raw.strip())]


def rows(words):
    """Recognised words as lines of text: those at the same height, left to right."""
    out: list = []
    for text, x, y, height in sorted(words, key=lambda w: -(w[2] + w[3] / 2)):
        mid = y + height / 2
        if out and abs(out[-1][0] - mid) < 0.6 * max(height, out[-1][1]):
            out[-1][2].append((x, text))
        else:
            out.append((mid, height, [(x, text)]))
    return ['  '.join(t for _, t in sorted(cells)) for _, _, cells in out]
