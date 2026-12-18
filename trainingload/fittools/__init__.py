"""FIT file tools (ADR 0051): read, check and, later, edit the athlete's own activity files, keeping everything in
them. A toolkit of its own inside the package: only trainingload.cli imports it, and ingest keeps its own reader
(platform/fit.py), which never reads position or serial numbers.

  profile   message and field numbers, base types (from the published FIT protocol)
  model     a file as segments of definitions and messages, each message kept as its own bytes
  codec     decode(bytes) -> FitFile and encode(FitFile) -> bytes, byte for byte for a sound file
  validate  what is wrong with a file
  info      what a file holds, with no coordinates or serial numbers
  run       the one module that reads a file from disk
"""
