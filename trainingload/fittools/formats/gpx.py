"""GPX 1.1: one track of the records that have a position, as Strava, Komoot and mapping apps read it. Heart rate,
cadence and temperature go in Garmin's TrackPointExtension v1, power as <power> in the extensions, where Strava
reads it. GPX has no laps, and a point without a position isn't GPX: an indoor session has no track to write."""
# the scanner's warning about parsing untrusted XML doesn't apply: this module builds a document, parses nothing
import xml.etree.ElementTree as ET   # nosec B405

from trainingload.fittools import formats as F
from trainingload.platform.errors import DataError

GPX = 'http://www.topografix.com/GPX/1/1'
TPX = 'http://www.garmin.com/xmlschemas/TrackPointExtension/v1'
XSI = 'http://www.w3.org/2001/XMLSchema-instance'
# the toolkit's sport names as Garmin's GPX files write them (sources/activity_files reads both)
TYPE = dict(ride='cycling', virtual_ride='virtual_ride', indoor_ride='indoor_cycling', gravel_ride='gravel_cycling',
            mtb_ride='mountain_biking', run='running', trail_run='trail_running', treadmill_run='treadmill_running',
            walk='walking', hike='hiking', swim='swimming', row='rowing')


def write(f, name=None):
    pts = F.points(f)
    track = [p for p in pts if p['lat'] is not None]
    if not track:
        raise DataError('The file has no GPS track, and GPX is one: convert to TCX for a session indoors.')
    # plain names and the namespaces declared on the root: the same text every time
    root = ET.Element('gpx', {'version': '1.1', 'creator': 'trainingload fittools', 'xmlns': GPX,
                              'xmlns:gpxtpx': TPX, 'xmlns:xsi': XSI,
                              'xsi:schemaLocation': f'{GPX} http://www.topografix.com/GPX/1/1/gpx.xsd '
                              f'{TPX} http://www.garmin.com/xmlschemas/TrackPointExtensionv1.xsd'})
    _sub(_sub(root, 'metadata'), 'time', F.iso(pts[0]['time']))
    trk = _sub(root, 'trk')
    if name:
        _sub(trk, 'name', name)
    sp = F.sport(f)
    _sub(trk, 'type', TYPE.get(sp, sp))
    seg = _sub(trk, 'trkseg')
    for p in track:
        _point(seg, p)
    ET.indent(root, '  ')
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding='utf-8') + b'\n', \
        dict(format='gpx', sport=TYPE.get(sp, sp), laps=0, points=len(track), track=True,
             left_out=len(pts) - len(track))


def _point(seg, p):
    el = _sub(seg, 'trkpt')
    el.set('lat', F.number(p['lat'], 7))
    el.set('lon', F.number(p['lon'], 7))
    if p['alt'] is not None:
        _sub(el, 'ele', F.number(p['alt'], 1))
    _sub(el, 'time', F.iso(p['time']))
    if all(p[k] is None for k in ('hr', 'cad', 'temp', 'power')):
        return
    ext = _sub(el, 'extensions')
    if p['power'] is not None:
        _sub(ext, 'power', F.number(int(p['power'])))
    if any(p[k] is not None for k in ('hr', 'cad', 'temp')):
        tpx = ET.SubElement(ext, 'gpxtpx:TrackPointExtension')
        for key, tag in (('temp', 'atemp'), ('hr', 'hr'), ('cad', 'cad')):   # the order the schema gives
            if p[key] is not None:
                ET.SubElement(tpx, f'gpxtpx:{tag}').text = F.number(p[key] if key == 'temp' else int(p[key]), 1)


def _sub(parent, name, text=None):
    el = ET.SubElement(parent, name)
    if text is not None:
        el.text = text
    return el
