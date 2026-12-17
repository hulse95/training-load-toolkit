"""The athlete's documents, for an assistant (ops/documents.py; ADR 0049)."""
import base64, importlib.util, io, json, os, unittest

from tests.helpers import CONFIG, TempRoot
from trainingload.assist import catalogue, formats, mcp
from trainingload.athlete import config
from trainingload.ops import documents
from trainingload.platform.errors import DataError

HAVE_PIL = importlib.util.find_spec('PIL') is not None
HAVE_PDF = HAVE_PIL and importlib.util.find_spec('pypdf') is not None


def pdf(*texts):
    """A PDF with one page for each text; an empty one has no text on it."""
    objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'', b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    kids = []
    for t in texts:
        s = f'BT /F1 12 Tf 72 700 Td ({t}) Tj ET'.encode() if t else b''
        kids.append(f'{len(objs) + 1} 0 R')
        objs += [f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {len(objs) + 2} 0 R '
                 '/Resources << /Font << /F1 3 0 R >> >> >>'.encode(),
                 b'<< /Length %d >>\nstream\n%s\nendstream' % (len(s), s)]
    objs[1] = f"<< /Type /Pages /Count {len(kids)} /Kids [{' '.join(kids)}] >>".encode()
    out, at = b'%PDF-1.4\n', []
    for i, o in enumerate(objs, 1):
        at.append(len(out))
        out += b'%d 0 obj\n%s\nendobj\n' % (i, o)
    xref = b''.join(b'%010d 00000 n \n' % x for x in at)
    return out + b'xref\n0 %d\n0000000000 65535 f \n%strailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF' % (
        len(objs) + 1, xref, len(objs) + 1, len(out))


class Case(unittest.TestCase):
    def setUp(self):
        self.t = self.enterContext(TempRoot(CONFIG))
        self.put('Knee/letter.txt', 'Dear patient')

    def put(self, name, data):
        p = os.path.join(self.t.dir, 'documents', name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'wb') as f:
            f.write(data.encode() if isinstance(data, str) else data)
        return p


class Files(Case):
    def test_listing_names_files_in_sub_folders_and_nothing_hidden(self):
        self.put('Knee/.DS_Store', 'x')
        self.put('.private/x.txt', 'x')
        self.put('Trips/visa.docx', 'x')
        r = documents.listing(self.t.paths)
        self.assertEqual([(d['path'], d['kind']) for d in r['documents']],
                         [('Knee/letter.txt', 'text'), ('Trips/visa.docx', 'unsupported')])
        self.assertEqual([d['path'] for d in documents.listing(self.t.paths, 'Knee')['documents']], ['Knee/letter.txt'])
        with self.assertRaisesRegex(DataError, 'Save it as a PDF'):
            documents.read(self.t.paths, 'Trips/visa.docx')

    def test_no_folder_yet(self):
        with TempRoot(CONFIG) as t:
            self.assertIn('No documents yet', documents.listing(t.paths)['note'])

    def test_nothing_outside_the_folder_is_read(self):
        self.put('.hidden.txt', 'x')
        os.symlink(self.t.paths.config_file, os.path.join(self.t.dir, 'documents', 'link.txt'))
        os.symlink(self.t.dir, os.path.join(self.t.dir, 'documents', 'linked'))
        for name in ('../config.json', 'Knee/../../config.json', self.t.paths.config_file, 'link.txt', 'linked/config.json',
                     '.hidden.txt', '..\\config.json', 'Knee', 'no.txt', '', 'a\0.txt', '/', 'Knee//letter.txt/..'):
            with self.subTest(name), self.assertRaises(DataError) as e:
                documents.read(self.t.paths, name)
            self.assertEqual(e.exception.code, 'not_found')
        for folder in ('..', 'linked', '/'):
            with self.subTest(folder), self.assertRaises(DataError):
                documents.listing(self.t.paths, folder)
        self.assertNotIn('link', str(documents.listing(self.t.paths)))

    def test_long_text_comes_in_parts_that_join_up(self):
        whole = ''.join(chr(97 + i % 26) for i in range(documents.PART_CHARS * 2 + 5))
        self.put('long.md', whole)
        got, page = '', 1
        while page:
            r = documents.read(self.t.paths, 'long.md', page)
            got, page = got + r['text'], r['next_page']
        self.assertEqual(got, whole)
        with self.assertRaisesRegex(DataError, 'no page 9'):
            documents.read(self.t.paths, 'long.md', 9)


@unittest.skipUnless(HAVE_PDF, 'needs pypdf and Pillow')
class PdfsAndPictures(Case):
    def test_a_pdfs_text_stops_before_a_page_without_any(self):
        self.put('a.pdf', pdf('First page', 'Second page', '', 'Last'))
        r = documents.read(self.t.paths, 'a.pdf')
        self.assertIn('[page 2]\nSecond page', r['text'])
        self.assertEqual((r['pages'], r['next_page']), (4, 3))
        r = documents.read(self.t.paths, 'a.pdf', 3)
        self.assertEqual((r['text'], r['next_page']), ('', 4))
        self.assertIsNone(documents.read(self.t.paths, 'a.pdf', 4)['next_page'])

    def test_a_scan_comes_as_a_picture(self):
        from PIL import Image
        b = io.BytesIO()
        Image.new('RGB', (300, 400), 'white').save(b, 'PDF')
        self.put('scan.pdf', b.getvalue())
        self.assertEqual(documents.read(self.t.paths, 'scan.pdf')['image']['mime_type'], 'image/jpeg')

    def test_a_photo_is_small_and_says_nothing_of_where_it_was_taken(self):
        from PIL import Image
        exif = Image.Exif()
        exif[0x010F] = 'CameraMaker'
        exif.get_ifd(0x8825)[1] = 'N'   # GPS
        b = io.BytesIO()
        Image.effect_noise((4000, 3000), 90).convert('RGB').save(b, 'JPEG', exif=exif)
        self.put('p.jpg', b.getvalue())
        raw = base64.b64decode(documents.read(self.t.paths, 'p.jpg')['image']['data'])
        self.assertLessEqual(len(raw), documents.MAX_JPEG)
        self.assertNotIn(b'CameraMaker', raw)
        with Image.open(io.BytesIO(raw)) as img:
            self.assertEqual((max(img.size), dict(img.getexif())), (documents.EDGE_PX, {}))

    def test_a_damaged_file_is_an_error_not_a_crash(self):
        for name in ('x.pdf', 'x.jpg'):
            for data in (b'', b'junk', pdf('x')[:200]):
                self.put(name, data)
                with self.subTest(name, data=data[:5]), self.assertRaises(DataError):
                    documents.read(self.t.paths, name)


class Permission(Case):
    def test_off_unless_exactly_true(self):
        for value, want in ((True, True), (False, False), ('true', False), (1, False)):
            self.t.write('config.json', dict(CONFIG, assistant={'read_documents': value}))
            self.assertIs(config.assistant_may_read_documents(self.t.paths), want, value)

    def test_not_offered_and_refused_until_allowed(self):
        names = {t['name'] for t in formats.tools('mcp')}
        self.assertFalse(names & {'list_documents', 'read_document'})
        self.assertNotIn('read_document', catalogue.instructions())
        ai = catalogue.Assistant(self.t.paths)
        for tool, args in (('list_documents', {}), ('read_document', {'path': 'Knee/letter.txt'})):
            r, err = ai.call(tool, args)
            self.assertTrue(err)
            self.assertEqual(r['code'], 'needs_approval')

    def test_allowed_over_mcp(self):
        srv = mcp.Server(catalogue.Assistant(self.t.paths, read_documents=True))

        def ask(method, **params):
            return srv.handle({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params})['result']
        self.assertIn('read_document', ask('initialize')['instructions'])
        self.assertIn('read_document', [t['name'] for t in ask('tools/list')['tools']])
        r = ask('tools/call', name='read_document', arguments={'path': 'Knee/letter.txt'})
        self.assertEqual(r['structuredContent']['text'], 'Dear patient')
        self.assertEqual(r['content'][-1]['text'], catalogue.UNTRUSTED)
        if HAVE_PIL:
            from PIL import Image
            Image.new('RGB', (20, 20)).save(os.path.join(self.t.dir, 'documents', 'p.png'))
            r = ask('tools/call', name='read_document', arguments={'path': 'p.png'})
            self.assertEqual([c['type'] for c in r['content']], ['text', 'image', 'text'])
            self.assertNotIn('image', r['structuredContent'])
            json.dumps(r)


if __name__ == '__main__':
    unittest.main()
