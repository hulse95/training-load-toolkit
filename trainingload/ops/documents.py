"""The athlete's own documents, for an assistant to read (ADR 0049): letters, notes, scans and photos that are no
training data, in documents/ in the data folder, in whatever sub-folders suit. Nothing here writes, or uses them in the
analysis.

listing() names the files; read() gives one, a part at a time: text as text, a PDF's text page by page (a scanned page
as a picture), a photo as a smaller copy without its metadata, which can hold where it was taken. PDFs need pypdf and
pictures Pillow, both optional: pip install pypdf pillow.

A path comes from a model, so it can be anything: only a file that really is inside documents/ is opened, never a
hidden one or a link.
"""
import base64, io, os
from datetime import date

from trainingload.platform.errors import DataError

TEXT = ('.txt', '.md', '.csv', '.tsv', '.json', '.log')
IMAGE = ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.tif', '.tiff')
MAX_FILES = 500
MAX_BYTES = 50_000_000      # of a file that is opened
PART_CHARS = 20_000         # of text in one answer
MAX_PAGE_CHARS = 60_000     # of one PDF page
EDGE_PX = 1500              # a picture's longest side: enough to read a letter
MAX_JPEG = 700_000          # bytes; some clients refuse an answer over 1 MB, and base64 adds a third
INSTALL = 'python3 -m pip install pypdf pillow'


def kind(name):
    ext = os.path.splitext(name)[1].lower()
    return 'text' if ext in TEXT else 'image' if ext in IMAGE else 'pdf' if ext == '.pdf' else 'unsupported'


def listing(paths, folder=''):
    """{documents: [{path, kind, kb, modified}], more}: the files under documents/, or a folder in it."""
    root = os.path.realpath(paths.documents)
    top = _inside(paths, folder) if folder else root
    if folder and not os.path.isdir(top):
        raise DataError(f'No folder {folder!r} in documents/; list_documents without a folder shows everything.', code='not_found')
    out = []
    for here, dirs, names in os.walk(top):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.'))
        for n in sorted(names):
            p = os.path.join(here, n)
            if n.startswith('.') or os.path.islink(p):
                continue
            st = os.stat(p)
            out.append(dict(path=os.path.relpath(p, root).replace(os.sep, '/'), kind=kind(n),
                            kb=round(st.st_size / 1000, 1), modified=date.fromtimestamp(st.st_mtime).isoformat()))
    res = dict(documents=out[:MAX_FILES], more=max(0, len(out) - MAX_FILES))
    return res if out else dict(res, note='No documents yet. The athlete can put files, in any sub-folders, in documents/ '
                                          'in their data folder.')


def _inside(paths, name):
    """The real path of `name` in documents/. Anything leading out of it, hidden or through a link is not found."""
    top = os.path.realpath(paths.documents)
    parts = name.replace('\\', '/').split('/')
    p = os.path.join(top, *parts)
    if '\0' in name or any(x.startswith('.') for x in parts) or os.path.isabs(name) or os.path.realpath(p) != os.path.normpath(p) \
            or not os.path.normpath(p).startswith(top + os.sep):
        raise DataError(f'No document {name!r}; list_documents gives the paths.', code='not_found')
    return p


def read(paths, name, page=1):
    """One part of a document: {path, kind, page, pages, next_page, text} or, for a picture, image {mime_type, data}."""
    p, k = _inside(paths, name), kind(name)
    if not os.path.isfile(p):
        raise DataError(f'No document {name!r}; list_documents gives the paths.', code='not_found')
    if k == 'unsupported':
        raise DataError(f"{name}: this kind of file can't be read. Save it as a PDF, text or JPEG beside it.")
    if os.path.getsize(p) > MAX_BYTES:
        raise DataError(f'{name} is over {MAX_BYTES // 1_000_000} MB, too large to read here.')
    with open(p, 'rb') as f:
        data = f.read()
    pages, part = {'text': _text, 'image': _image, 'pdf': _pdf}[k](name, data, page)
    after = part.pop('last', page) + 1
    return dict(path=name, kind=k, page=page, pages=pages, next_page=after if after <= pages else None, **part)


def _in_range(name, page, pages):
    if not 1 <= page <= pages:
        raise DataError(f'{name} has {pages} page(s); there is no page {page}.', code='not_found')


def _text(name, data, page):
    s = data.decode('utf-8-sig', errors='replace')
    pages = max(1, -(-len(s) // PART_CHARS))
    _in_range(name, page, pages)
    return pages, dict(text=s[(page - 1) * PART_CHARS:page * PART_CHARS])


def _image(name, data, page):
    _in_range(name, page, 1)
    return 1, dict(image=_picture(name, data))


def _picture(name, data):
    """A picture as a JPEG small enough to send, upright, and with none of the original's metadata."""
    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise DataError(f'Reading pictures needs Pillow: {INSTALL}')
    try:
        with Image.open(io.BytesIO(data)) as src:
            img = ImageOps.exif_transpose(src).convert('RGB')
        img.thumbnail((EDGE_PX, EDGE_PX))
        for quality in (85, 70, 50, 30):
            out = io.BytesIO()
            img.save(out, 'JPEG', quality=quality, exif=b'')
            if out.tell() <= MAX_JPEG:
                break
    except Exception as e:   # noqa: BLE001 - a damaged or hostile file fails in many ways; none may stop the server
        raise DataError(f"{name}: the picture can't be read ({type(e).__name__}).")
    return dict(mime_type='image/jpeg', data=base64.b64encode(out.getvalue()).decode())


def _pdf(name, data, page):
    """Pages from `page` on, as many as fit in one answer; a page that is only a scan comes by itself, as a picture."""
    try:
        import pypdf
    except ImportError:
        raise DataError(f'Reading PDFs needs pypdf: {INSTALL}')
    try:
        doc = pypdf.PdfReader(io.BytesIO(data))
        if doc.is_encrypted and not doc.decrypt(''):
            raise DataError(f'{name} needs a password. Save a copy without one.')
        pages = len(doc.pages)
        _in_range(name, page, pages)
        text, last = '', page
        for n in range(page, pages + 1):
            t = (doc.pages[n - 1].extract_text() or '').strip()[:MAX_PAGE_CHARS]
            if n > page and (not t or len(text) + len(t) > PART_CHARS):
                break
            text, last = f'{text}\n\n[page {n}]\n{t}'.strip(), n
            if not t:
                return pages, _scan(name, doc.pages[n - 1])
        return pages, dict(text=text, last=last)
    except DataError:
        raise
    except Exception as e:   # noqa: BLE001 - a damaged or hostile file fails in many ways; none may stop the server
        raise DataError(f"{name}: the PDF can't be read ({type(e).__name__}).")


def _scan(name, page):
    pictures = [x.data for x in page.images]
    if not pictures:
        return dict(text='', note='This page has no text or picture that can be read.')
    return dict(image=_picture(name, max(pictures, key=len)), note='A scanned page: no text in the file, so here is its picture.')
