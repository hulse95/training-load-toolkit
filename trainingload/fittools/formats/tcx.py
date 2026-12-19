"""TCX: Garmin's Training Center Database v2, as Garmin Connect, Strava and TrainingPeaks read it. One activity, its
laps with their totals, and a track point a record: time, position, altitude, distance, heart rate, cadence, and
speed and power in Garmin's ActivityExtension v2."""
# the scanner's warning about parsing untrusted XML doesn't apply: this module builds a document, parses nothing
import xml.etree.ElementTree as ET   # nosec B405

from trainingload.fittools import formats as F

TCD = 'http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2'
AX = 'http://www.garmin.com/xmlschemas/ActivityExtension/v2'
XSI = 'http://www.w3.org/2001/XMLSchema-instance'
SPORT = {'run': 'Running', 'trail_run': 'Running', 'treadmill_run': 'Running', 'track_run': 'Running',
         'virtual_run': 'Running'}   # TCX knows Running, Biking and Other
TRIGGER = {0: 'Manual', 1: 'Time', 2: 'Distance', 3: 'Location', 4: 'Location', 5: 'Location', 7: 'Manual'}


def write(f):
    pts = F.points(f)
    sp = F.sport(f)
    tcx_sport = SPORT.get(sp) or ('Biking' if sp.endswith('ride') else 'Other')
    # plain names and the namespaces declared on the root, as Garmin writes it: the same text every time
    root = ET.Element('TrainingCenterDatabase', {'xmlns': TCD, 'xmlns:ns3': AX, 'xmlns:xsi': XSI,
                      'xsi:schemaLocation': f'{TCD} http://www.garmin.com/xmlschemas/TrainingCenterDatabasev2.xsd'})
    act = _sub(_sub(root, 'Activities'), 'Activity', Sport=tcx_sport)
    _sub(act, 'Id', text=F.iso(pts[0]['time']))
    for lap in F.laps(f, pts):
        _lap(act, lap)
    _creator(act)
    ET.indent(root, '  ')
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding='utf-8') + b'\n', \
        dict(format='tcx', sport=tcx_sport, laps=len(act.findall('Lap')), points=len(pts),
             track=F.has_track(pts))


def _lap(act, lap):
    el = _sub(act, 'Lap', StartTime=F.iso(lap['start']))
    timer = lap['timer'] if lap['timer'] is not None else (lap['end'] - lap['start']).total_seconds()
    _sub(el, 'TotalTimeSeconds', text=F.number(timer, 1))
    _sub(el, 'DistanceMeters', text=F.number(lap['distance'] or 0.0, 2))
    if lap['max_speed'] is not None:
        _sub(el, 'MaximumSpeed', text=F.number(lap['max_speed'], 3))
    _sub(el, 'Calories', text=F.number(int(lap['calories'] or 0)))
    if lap['avg_hr'] is not None:
        _sub(_sub(el, 'AverageHeartRateBpm'), 'Value', text=F.number(int(lap['avg_hr'])))
    if lap['max_hr'] is not None:
        _sub(_sub(el, 'MaximumHeartRateBpm'), 'Value', text=F.number(int(lap['max_hr'])))
    _sub(el, 'Intensity', text='Active')
    if lap['avg_cad'] is not None:
        _sub(el, 'Cadence', text=F.number(int(lap['avg_cad'])))
    _sub(el, 'TriggerMethod', text=TRIGGER.get(lap['trigger'], 'Manual'))
    track = _sub(el, 'Track')
    for p in lap['points']:
        _point(track, p)
    if lap['avg_power'] is not None or lap['max_power'] is not None:
        lx = _ax(_sub(el, 'Extensions'), 'LX')
        if lap['avg_power'] is not None:
            _ax(lx, 'AvgWatts', F.number(int(lap['avg_power'])))
        if lap['max_power'] is not None:
            _ax(lx, 'MaxWatts', F.number(int(lap['max_power'])))


def _point(track, p):
    tp = _sub(track, 'Trackpoint')
    _sub(tp, 'Time', text=F.iso(p['time']))
    if p['lat'] is not None:
        pos = _sub(tp, 'Position')
        _sub(pos, 'LatitudeDegrees', text=F.number(p['lat'], 7))
        _sub(pos, 'LongitudeDegrees', text=F.number(p['lon'], 7))
    if p['alt'] is not None:
        _sub(tp, 'AltitudeMeters', text=F.number(p['alt'], 1))
    if p['dist'] is not None:
        _sub(tp, 'DistanceMeters', text=F.number(p['dist'], 2))
    if p['hr'] is not None:
        _sub(_sub(tp, 'HeartRateBpm'), 'Value', text=F.number(int(p['hr'])))
    if p['cad'] is not None:
        _sub(tp, 'Cadence', text=F.number(int(p['cad'])))
    if p['speed'] is not None or p['power'] is not None:
        tpx = _ax(_sub(tp, 'Extensions'), 'TPX')
        if p['speed'] is not None:
            _ax(tpx, 'Speed', F.number(p['speed'], 3))
        if p['power'] is not None:
            _ax(tpx, 'Watts', F.number(int(p['power'])))


def _creator(act):
    """The program that wrote the file (the schema's order: Name, UnitId, ProductID, Version), not the device: the
    FIT file keeps that."""
    creator = _sub(act, 'Creator', **{'xsi:type': 'Device_t'})
    _sub(creator, 'Name', text='trainingload fittools')
    _sub(creator, 'UnitId', text='0')
    _sub(creator, 'ProductID', text='0')
    version = _sub(creator, 'Version')
    _sub(version, 'VersionMajor', text='1')
    _sub(version, 'VersionMinor', text='0')


def _sub(parent, name, text=None, **attrs):
    el = ET.SubElement(parent, name, attrs)
    if text is not None:
        el.text = text
    return el


def _ax(parent, name, text=None):
    el = ET.SubElement(parent, f'ns3:{name}')
    if text is not None:
        el.text = text
    return el
