"""FIT file tools (ADR 0051): read, check and edit the athlete's own activity files, keeping everything in them.
A toolkit of its own inside the package: only trainingload.cli imports it, and ingest keeps its own reader
(platform/fit.py), which never reads position or serial numbers.

  profile   message and field numbers, base types (from the published FIT protocol)
  model     a file as segments of definitions and messages, each message kept as its own bytes
  codec     decode(bytes) -> FitFile and encode(FitFile) -> bytes, byte for byte for a sound file
  validate  what is wrong with a file
  info      what a file holds, with no coordinates or serial numbers
  edit      changing values in messages (and adding a field a layout lacks), without touching the rest
  summary   lap and session totals worked out again from the records
  structure what the edits that change a file's structure share: places, laps and sessions built again, settle
  edits/    one module per tool: device, sport, shift, power (and spikes), strip, elevation; trim (and cut), laps,
            combine (join, merge), gaps, repair
  tools     the tools by name, with the options each takes
  formats/  the file written as TCX, GPX or CSV
  from_gpx  the other way: a GPX recording, or a route given its times, as a FIT activity (ADR 0111)
  run       the one module that reads a file from disk, and writes an edited one
"""
