"""Change the device a file says recorded it: file_id, and the creator in device_info (device_index 0).
Garmin Connect computes training status, load and Training Effect only for its own devices, so this is how a
trainer app's ride counts there; the warning says what that means."""
from trainingload.domain import devices
from trainingload.fittools import edit, profile as P
from trainingload.platform.errors import DataError

WARNING = ('Garmin Connect will credit this activity to a device that did not record it: its training status, load '
           'and Training Effect will be worked out from data that came from somewhere else. Keep the original file.')


def resolve(name=None, manufacturer=None, product=None):
    """(manufacturer, product) from a device name ('Edge 830'), or the numbers themselves."""
    if name:
        key = name.strip().lower()
        for model, numbers in devices.GARMIN_MODELS.items():
            if model.lower() == key:
                return devices.GARMIN, numbers[0]
        for num, maker in devices.MANUFACTURERS.items():
            if maker.lower() == key:
                return num, product
        close = sorted(m for m in devices.GARMIN_MODELS if key in m.lower())[:8]
        raise DataError(f'No device called {name!r}.' + (f" Did you mean: {', '.join(close)}?" if close else
                                                         ' Give --manufacturer and --product numbers instead.'))
    if manufacturer is None:
        raise DataError('Say which device: a name such as "Edge 830", or --manufacturer (and --product) numbers.')
    return manufacturer, product


def change(f, manufacturer, product=None, serial=None):
    """product None: the maker's own number is cleared (another maker's product number would name the wrong
    thing). serial None: the serial number stays as it was."""
    if f.first(P.FILE_ID) is None:
        raise DataError('The file has no file_id message to change.')
    before = _name(f)
    values = {1: manufacturer, 2: product, **({3: serial} if serial is not None else {})}
    out, _ = edit.set_fields(f, P.FILE_ID, values)
    if _has(out, P.FILE_ID, 8):   # a product name would still name the old device
        out, _ = edit.set_fields(out, P.FILE_ID, {8: None})
    creator = {2: manufacturer, 4: product, **({3: serial} if serial is not None else {})}
    is_creator = lambda m: m.get('device_index') == P.CREATOR
    out, n = edit.set_fields(out, P.DEVICE_INFO, creator, where=is_creator) if any(
        is_creator(m) for m in f.messages(P.DEVICE_INFO)) else (out, 0)
    if n and _has(out, P.DEVICE_INFO, 27):
        out, _ = edit.set_fields(out, P.DEVICE_INFO, {27: None}, where=is_creator)
    after = _name(out)
    changes = [f'device: {before or "unknown"} -> {after or "unknown"}'
               + (' (file_id and the creator in device_info)' if n else ' (file_id)')]
    if serial is not None:
        changes.append('serial number replaced')
    return edit.Edited(out, changes, [WARNING] if manufacturer == devices.GARMIN else [])


def _has(f, num, field):
    return any(field in m.raw() for m in f.messages(num))


def _name(f):
    v = f.first(P.FILE_ID).values() if f.first(P.FILE_ID) else {}
    return v.get('product_name') or devices.name(v.get('manufacturer'), v.get('product'))
