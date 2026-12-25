"""The test suite. It never reads or writes the real OS keychain (platform/secrets.py): tests fake it.
Nor does it open a file on screen (cli/host.py)."""
import os

os.environ['TRAININGLOAD_KEYCHAIN'] = 'off'
os.environ['TRAININGLOAD_OPEN'] = 'off'
