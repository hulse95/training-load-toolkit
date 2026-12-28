# 0112: The same on a Mac, Windows and Linux

**Status:** accepted. Extends [0107](0107-a-refresh-every-day-by-itself.md).

## Context
The toolkit grew up on a Mac. Elsewhere the analysis ran, but the daily refresh, reading a scan, the file to double-click and, on
Windows, time zones, private files and saved keys were missing or did nothing, some without saying so. Nothing had been run on Windows.

## Decision
| | Mac | Windows | Linux |
|---|---|---|---|
| Daily refresh | launchd | Task Scheduler | systemd, for the account |
| API keys | Keychain (`security`) | Credential Manager (`keyring`) | Secret Service (`keyring`) |
| Private files | owner-only modes | an access list on the data folder | owner-only modes |
| Text in a scan or photo | Vision, PDFKit | Windows.Media.Ocr | `tesseract`, `pdftoppm`, `pdftotext` |
| Time zones | the system's | `tzdata`, `tzlocal` | the system's |
| File to double-click | `.command` | `.cmd` | `.desktop` |

- **The system's own means first**, a package only where Python lacks something: `tzdata` and `tzlocal` on Windows, `keyring` off a Mac.
  `pip` installs them there by itself; on a Mac there are still none. On Linux all but saving keys works without.
- `platform/windows.py` holds what only Windows needs; `cli/schedulers.py` the three schedulers, behind the same calls.
- **On Windows, private is the data folder's access list**: the account, the system and administrators, taken on by all in it. A data
  folder the toolkit makes gets it at once; `tl status` says when another account can open one, and `tl data private` sets it.
- What the toolkit writes is UTF-8, and names in the manifest, the change log and backups use `/`, so a data folder can move between systems.
- **CI runs the suite on all three**, and a `live` job has each real scheduler, keychain and text recognition do its work once.

## Not the same
- Windows' and Linux's schedulers run the refresh only while its owner is logged in (Linux: or lingering). None stores a password.
- A HEIC photo is read on Linux only if tesseract can open it, and on Windows only with Microsoft's HEIF extension.
- A Linux without systemd is told to have cron run `tl schedule run`.

## Consequences
Adapters use the shared time and file code, so stored extracts are converted again once after this change (ADR 0032).
