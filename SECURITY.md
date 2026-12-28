# Security

The toolkit runs on your computer, for one person, and holds that person's health data. There is no hosted service.
This page says how to report a problem, what is protected from what, and what is not.

## Reporting a vulnerability

Only the latest version on `main` gets fixes.

Use **Report a vulnerability** under this repository's *Security* tab if it is offered. If it isn't, open an issue that
says only that you have a security report, and wait for a private channel. Don't put the details, real health data,
keys or tokens in a public issue. This is a spare-time project: expect a reply in days, not hours.

## What is protected

| What | Where it lives |
|---|---|
| Health and training data (activities, sleep, HRV, weight, illness) | Files in the project folder, readable by your account only |
| Garmin and Strava keys and tokens | The operating system's keychain, never a file |
| Your plan, events, thresholds and corrections | Files in the project folder; changes are logged, and plan versions kept |

## Threat model

| Threat | What stops it | What is left |
|---|---|---|
| **A web page you visit** talks to `tl serve` | It listens on 127.0.0.1 only, checks the Host and Origin, and needs a key made for each session | The key is in the link, so it is in your browser's history, and in a file only you can read (`tl-serve-open.html`), until `tl serve` stops |
| **Text from a service** (an activity name) runs as code in the dashboard | Text is never inserted as HTML, data is escaped, and a Content Security Policy blocks outside content. Under `tl serve` only the page's own script runs | The `dashboard.html` file has no per-page key for its script, so its policy is looser |
| **An AI assistant is misled**, by text in your data or its own mistake | It reads summaries, and your documents only if you turn that on, and can propose changes but not write them: you apply each one. Results are marked as data, not instructions | See *AI assistants* below |
| **A hostile file** (GPX, TCX, FIT, zip) | XML that declares a document type or entities is refused, activity files and CSVs unpack up to 256 MB and JSON bundles up to 2 GB, and a bad file is rejected whole | A very large Apple Health export is streamed, so it takes time rather than memory |
| **Another account on this computer** | Files are readable by you only, keys are never on a command line, and `tl serve` needs its key | An administrator can read everything |
| **A key sent to the wrong place** | HTTPS, and a redirect to another host never carries the key | |
| **Your data published by accident** | `.gitignore` lists what may be committed and ignores the rest; gitleaks scans every commit; `tools/check_private.py`, once installed, compares each commit and push with your data folder | It finds exact values, not a fact in other words |
| **A compromised dependency or CI action** | A Mac needs no packages, Windows `keyring`, `tzdata` and `tzlocal`, Linux `keyring`; pypdf and Pillow are optional. Actions are pinned to a commit, CI has a read-only token, and pip-audit, CodeQL and Dependabot look for known problems | Python packages are not pinned by hash |

**Not protected against:** someone using your account, or malware running in it. Turn on disk encryption (FileVault,
BitLocker) and lock your screen. Backups (`tl data backup`) and exports (`tl export`) are not encrypted: keep them on a drive that is.

### AI assistants

- What an assistant reads (summaries, never raw samples or GPS) goes to the company that runs it.
- `"assistant": {"read_documents": true}` lets it list and open every file in `documents/`, and nothing outside it. Photos
  go without their metadata. It is off by default ([ADR 0049](docs/adr/0049-documents-for-an-assistant.md)).
- By default `tl mcp` offers no way to write. Approve a proposal under *Tools, Waiting for your yes* in `tl serve`, or
  with `tl changes apply <id>`.
- `"assistant": {"may_apply": true}` in `config.json` lets an assistant write after asking you. Then only its
  instructions hold it to asking.
- **An assistant that can run commands** (Claude Code, for example) can run `tl` itself, including its `--apply`. No
  setting here can stop that: that assistant's own permission prompts are the control, so read what it asks to run.

## Principles

1. **Least privilege.** Front-ends and CI get only what they need; an assistant can't write.
2. **Secure by default.** The safe setting is the one you get without configuring anything.
3. **Keep less.** Locations, profile details and anything unused are dropped before data is stored.
4. **Treat input as hostile.** Files, services and assistants are checked at the edge, with limits.
5. **More than one layer.** Escaping and a browser policy; a host check and a key.
6. **Fail closed.** An unreadable setting, a failed check or a stale preview means nothing is written.
7. **A person decides.** Changes are previewed, what is written is what was shown, and each is logged.
8. **Reversible.** Extracts are never edited, and plan changes can be undone.

`tests/test_security.py` and `tests/test_web.py` hold these in place. The reasons are in
[ADR 0042](docs/adr/0042-security-by-design.md).
