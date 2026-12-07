"""Garmin Personal API adapter: bundles from the Garmin API connector (tl pull garmin with a key; schema 1) -> canonical.

The bundle has the same layout as the browser pull's (sources.garmin), so the conversion is the same and the
activities keep the same uids (garmin:<activity id>): a browser pull and an API pull update the same records. Only
meta.source differs, which is how the two are told apart, and the method in the extract's name (api, not browser).
"""
from trainingload.sources import garmin

KEY = 'garmin_api'
METHOD = 'api'   # how the data was got; part of the extract folder's name
SOURCE = 'Garmin Connect Personal API'   # meta.source of the connector's bundles
RAW_SCHEMA = garmin.RAW_SCHEMA


def detect(raw):
    return raw.get('schema') == RAW_SCHEMA and SOURCE in str((raw.get('meta') or {}).get('source', ''))


def validate_raw(raw):
    return garmin.validate_raw(raw)


def to_canonical(raw, options=None):
    out = garmin.to_canonical(raw, options)
    out['meta']['adapter'] = KEY   # the source stays "garmin": same uids and daily rows as the browser pull
    return out
