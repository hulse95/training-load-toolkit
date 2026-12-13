"""Garmin Personal API adapter: bundles from the Garmin API connector (tl pull garmin with a key; schema 1) -> canonical.

The bundle has the same layout as the browser pull's (sources.garmin), so the conversion is the same and the
activities keep the same uids (garmin:<activity id>): a browser pull and an API pull update the same records. Only
meta.source differs, which is how the two are told apart, and the method in the extract's name (api, not browser).
"""
from trainingload.sources import garmin, locations

KEY = 'garmin_api'
METHOD = 'api'   # how the data was got; part of the extract folder's name
SOURCE = 'Garmin Connect Personal API'   # meta.source of the connector's bundles
RAW_SCHEMA = garmin.RAW_SCHEMA

# stored without where each activity happened (ADR 0030): ingest stores trim()'s copy, tl data trim cuts older ones
TRIM_NOTE = locations.NOTE
TRIM_CHECKS_BUNDLE = True   # a trimmed copy must convert to the very same bundle, daily data included
trim, stored_digest, stored_name, has_locations = (locations.trim, locations.stored_digest, locations.stored_name,
                                                   locations.has_locations)


def detect(raw):
    return raw.get('schema') == RAW_SCHEMA and SOURCE in str((raw.get('meta') or {}).get('source', ''))


def validate_raw(raw):
    return garmin.validate_raw(raw)


def to_canonical(raw, options=None):
    out = garmin.to_canonical(raw, options)
    out['meta']['adapter'] = KEY   # the source stays "garmin": same uids and daily rows as the browser pull
    return out
