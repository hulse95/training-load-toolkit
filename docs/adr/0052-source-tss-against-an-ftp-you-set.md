# 0052 · A source's TSS is scored again on an FTP you set

**Status:** Accepted (2026-12-19). Amends [0040](0040-source-tss-from-a-wrong-ftp.md).

## Context
ADR 0040 keeps a source's power-based TSS unless the FTP behind it (NP ÷ its IF) is more than a third from ours, as an
estimate and a source commonly differ by 5 to 20% and neither is clearly right. That holds for an estimate, a source's
own FTP or a back-filled one. It doesn't for an FTP the athlete set from a test: it is the better figure, and the
source's TSS still rests on what the device held then. After a ramp test, backdating the new FTP changed only the rides
the toolkit scores itself; rides with the device's own TSS kept their score on the old FTP, 7% higher, and each had to
be corrected by hand.

## Decision
- When the FTP in force on the day is the athlete's own (`thresholds.history` or a fixed one in `config.json`: what
  `tl thresholds set` writes), a source's TSS on an FTP more than 3% from it is scored from NP and that FTP (method
  `np`), as in ADR 0040. 3% is what an IF given to two decimals leaves unsure of the source's FTP.
- Against an estimate, a source's FTP or a back-filled one, the third stands.
- The rest of ADR 0040 is unchanged: the source's TSS stands with no NP or IF, or when ours would put the session above
  IF 1.05; `tss_from_np: false` turns it off; a correction comes first.

## Consequences
- Backdating an FTP with `tl thresholds set --from` re-scores every ride in the period, whatever scored it.
- A session's TSS from NP uses its moving time, so it can differ slightly from the source's own figure on the same FTP.
