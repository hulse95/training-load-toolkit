"""The text of a PDF or a picture, read on this computer (ADR 0097): nothing is sent anywhere or kept.

On a Mac and on Windows: the system's own text recognition (Vision and PDFKit through osascript; Windows.Media.Ocr through
PowerShell), with nothing to install. On Linux: the pdftotext, pdftoppm and tesseract commands, if they are there. The bytes come from a file someone picked, so what they are is decided by how they
begin, never by a name; they go to a private temporary folder, under a name of ours, which is deleted straight after."""
import glob, json, os, shutil, subprocess, sys, tempfile

from trainingload.platform import files, windows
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


# the same in Windows PowerShell: each line recognised in a picture, or in a PDF's pages drawn as pictures
POWERSHELL = r'''$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
foreach ($t in 'Windows.Storage.StorageFile,Windows.Storage', 'Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams',
  'Windows.Media.Ocr.OcrEngine,Windows.Foundation', 'Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics',
  'Windows.Data.Pdf.PdfDocument,Windows.Data.Pdf') { [Type]::GetType("$t,ContentType=WindowsRuntime", $true) | Out-Null }
$tasks = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 }
$op = $tasks | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
$act = $tasks | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | Select-Object -First 1
function Await($what, [Type]$type) { $t = $op.MakeGenericMethod($type).Invoke($null, @($what)); $t.Wait() | Out-Null; $t.Result }
function Out-Pages($o) { ConvertTo-Json $o -Depth 6 -Compress; exit }
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) { Out-Pages @{ error = 'language' } }
function Words($stream) {
  $dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $w = $dec.OrientedPixelWidth; $h = $dec.OrientedPixelHeight
  $side = [Math]::Max($dec.PixelWidth, $dec.PixelHeight)   # a small picture is enlarged: a word of two letters is missed otherwise
  $k = [Math]::Min([Windows.Media.Ocr.OcrEngine]::MaxImageDimension / $side, [Math]::Min(2.5, [Math]::Max(1.0, 4000 / $side)))
  $tr = [Windows.Graphics.Imaging.BitmapTransform]::new()
  $tr.InterpolationMode = [Windows.Graphics.Imaging.BitmapInterpolationMode]::Fant
  $tr.ScaledWidth = [uint32][Math]::Floor($dec.PixelWidth * $k); $tr.ScaledHeight = [uint32][Math]::Floor($dec.PixelHeight * $k)
  $bmp = Await ($dec.GetSoftwareBitmapAsync([Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8, [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied,
    $tr, [Windows.Graphics.Imaging.ExifOrientationMode]::RespectExifOrientation, [Windows.Graphics.Imaging.ColorManagementMode]::DoNotColorManage)) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $got = Await ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
  foreach ($ln in $got.Lines) {
    $x = [double]::MaxValue; $y = $x; $end = 0.0
    foreach ($o in $ln.Words) { $b = $o.BoundingRect; $x = [Math]::Min($x, $b.X); $y = [Math]::Min($y, $b.Y); $end = [Math]::Max($end, $b.Y + $b.Height) }
    @{ t = $ln.Text; x = $x / ($w * $k); y = 1 - $end / ($h * $k); h = ($end - $y) / ($h * $k) }
  }
}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:TL_FILE)) ([Windows.Storage.StorageFile])
if (-not $env:TL_FILE.EndsWith('.pdf')) {
  $s = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
  try { $lines = @(Words $s) } finally { $s.Dispose() }
  Out-Pages @{ pages = @(@{ words = $lines }) }
}
try { $doc = Await ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($file)) ([Windows.Data.Pdf.PdfDocument]) }
catch { $e = $_.Exception; while ($e.InnerException) { $e = $e.InnerException }
  Out-Pages @{ error = $(if ($e.HResult -eq -2147023573) { 'locked' } else { 'damaged' }) } }
$most = [int]$env:TL_PAGES; $pages = @()
for ($i = 0; $i -lt [Math]::Min($doc.PageCount, $most); $i++) {
  $page = $doc.GetPage($i); $s = [Windows.Storage.Streams.InMemoryRandomAccessStream]::new(); $o = [Windows.Data.Pdf.PdfPageRenderOptions]::new()
  $k = 2200 / [Math]::Max([Math]::Max($page.Size.Width, $page.Size.Height), 1)
  $o.DestinationWidth = [uint32]($page.Size.Width * $k); $o.DestinationHeight = [uint32]($page.Size.Height * $k)
  $act.Invoke($null, @($page.RenderToStreamAsync($s, $o))).Wait() | Out-Null
  $pages += @{ words = @(Words $s) }; $s.Dispose(); $page.Dispose()
}
Out-Pages @{ pages = $pages; more = [Math]::Max(0, [int]$doc.PageCount - $most) }
'''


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
            pages = _mac(path, name) if sys.platform == 'darwin' else _windows(path, ext, name) if sys.platform == 'win32' else _commands(path, ext, name)
        except subprocess.TimeoutExpired:
            raise DataError(f'{name} took more than {SECONDS} seconds to read. Try only the pages with the results.') from None
    ways = [[ln for text, _ in pages for ln in _lines(text)], [ln for _, words in pages for ln in rows(words)]]
    return [w for w in ways if w]


def _mac(path, name):
    r = subprocess.run(['/usr/bin/osascript', '-l', 'JavaScript', '-', path, str(MAX_PAGES)], input=SCRIPT, capture_output=True, encoding='utf-8',
                       timeout=SECONDS, check=False)
    return [(p['text'], p['words'] or []) for p in _answer(r.stdout, name, "this Mac's")]


def _answer(said, name, whose):
    """The pages in what a script said, or why there are none."""
    try:
        got = json.loads(said)
    except ValueError:
        raise ToolkitError(f"{name}: {whose} text recognition didn't answer. Fill in the results by hand instead.") from None
    if got.get('error') == 'language':
        raise ToolkitError('Windows has no text recognition for your languages: add one under Settings > Time & language > Language. Or fill in '
                           'the results by hand.')
    if got.get('error'):
        raise DataError(f'{name} needs a password. Save a copy without one.' if got['error'] == 'locked' else f"{name}: the PDF can't be read. It may be damaged.")
    if got.get('more'):
        raise _too_long(name)
    return got['pages']


def _windows(path, ext, name):
    """Windows draws a PDF but doesn't give its own text: that is pypdf's, where it is installed."""
    r = windows.powershell(POWERSHELL, timeout=SECONDS, TL_FILE=path, TL_PAGES=str(MAX_PAGES))
    pages = [[(w['t'], w['x'], w['y'], w['h']) for w in p['words'] or []] for p in _answer(r.stdout, name, "Windows'")]
    own = _pypdf(path) if ext == '.pdf' else []
    return [(own[i] if i < len(own) else '', words) for i, words in enumerate(pages)]


def _pypdf(path):
    """A PDF's own text, page by page; [] without pypdf (an optional dependency), or where it can't make sense of the file."""
    try:
        import pypdf
    except ImportError:
        return []
    try:
        with pypdf.PdfReader(path) as doc:
            return [p.extract_text(extraction_mode='layout') or '' for p in doc.pages[:MAX_PAGES + 1]]
    except Exception:   # noqa: BLE001 - whatever an odd PDF makes it raise: the pictures of its pages are still read
        return []


def _too_long(name):
    """Not read in part without a word: the results may be on the last page."""
    return DataError(f'{name} has more than {MAX_PAGES} pages, the most that can be read. Save the ones with the results as a PDF of their own.')


def _commands(path, ext, name):
    """On Linux. A PDF: its own text, and what its pages say as pictures where the commands for that are there."""
    if ext != '.pdf':
        return [(_tesseract(_command('tesseract', 'a picture', 'tesseract-ocr'), path), [])]
    if shutil.which('pdftotext'):
        r = _said([shutil.which('pdftotext'), '-layout', '-l', str(MAX_PAGES + 1), path, '-'])
        text, count = r, r.count('\f')   # it ends each page with one
    else:
        own = _pypdf(path)
        if not own:
            _command('pdftotext', 'a PDF', 'poppler-utils')
        text, count = '\n'.join(own), len(own)
    if count > MAX_PAGES:
        raise _too_long(name)
    return [(text, [])] + [('', _as_words(p)) for p in _drawn(path)]


def _command(tool, what, package):
    found = shutil.which(tool)
    if not found:
        raise ToolkitError(f'Reading {what} on this computer needs the {tool} command ({package} on most Linux systems: '
                           'sudo apt install poppler-utils tesseract-ocr). Or fill in the results by hand.')
    return found


def _said(args):
    return subprocess.run(args, capture_output=True, encoding='utf-8', errors='replace', timeout=SECONDS, check=False).stdout


def _tesseract(tool, path):
    return _said([tool, path, '-', '--psm', '6'])


def _drawn(path):
    """What each page of a PDF says as a picture (a scan has no text of its own), if both commands are there."""
    draw, tool = shutil.which('pdftoppm'), shutil.which('tesseract')
    if not draw or not tool:
        return []
    to = os.path.join(os.path.dirname(path), 'page')
    _said([draw, '-r', '200', '-gray', '-png', '-l', str(MAX_PAGES), path, to])
    return [_tesseract(tool, p) for p in sorted(glob.glob(glob.escape(to) + '*.png'))]


def _as_words(text):
    """Lines already put together, as rows() takes them: each at a height of its own."""
    lines = _lines(text)
    return [(ln, 0.0, 1 - (i + 1) / len(lines), 0.5 / len(lines)) for i, ln in enumerate(lines)]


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
