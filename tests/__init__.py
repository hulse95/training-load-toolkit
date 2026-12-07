"""The test suite. It never reads or writes the real OS keychain (platform/secrets.py): tests fake it."""
import os

os.environ['TRAININGLOAD_KEYCHAIN'] = 'off'
