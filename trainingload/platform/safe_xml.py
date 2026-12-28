"""An XML file someone else wrote, parsed safely: one that declares a document type, which is where entities are
declared, is refused before it is parsed, as it could be built to expand without end. (The adapters in sources/ keep
their own check: their code is part of the version every stored extract was converted with, ADR 0032.)"""
import xml.etree.ElementTree as ET
# the scanner's warning about untrusted XML is answered here: this parser only looks for a document type to refuse
from xml.parsers import expat   # nosec B407


class _AtRoot(Exception):
    pass


def parse(data):
    """bytes -> the root element. ValueError if it isn't XML, or declares a document type."""
    def refuse(*_):
        raise ValueError('it declares a document type or entities, which an activity file never does')

    def root(*_):
        raise _AtRoot

    p = expat.ParserCreate()
    p.StartDoctypeDeclHandler, p.StartElementHandler = refuse, root
    try:
        p.Parse(data, True)   # the parser finds the encoding, so none hides a document type
    except _AtRoot:
        pass
    except expat.ExpatError as e:
        raise ValueError(f'not readable XML ({e})') from None
    try:
        return ET.fromstring(data)   # nosec B314 - checked above
    except ET.ParseError as e:
        raise ValueError(f'not readable XML ({e})') from None
