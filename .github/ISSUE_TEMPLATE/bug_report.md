---
name: Bug Report
about: Report a crash, false positive, or unexpected behavior in thinkpad-opt
title: "[Bug] "
labels: bug
---

### Describe the issue
What happened, and what did you expect to happen?

### Command run
```bash
# e.g., ./thinkpad-opt audit
```

### Privacy-Safe System Report
Run `./thinkpad-opt report` and paste the output below:

```markdown
<!-- paste thinkpad-opt report output here -->
```

### Privacy Checklist
- [ ] I used `thinkpad-opt report` (or redacted `audit --json`, **not** `--raw`).
- [ ] I did **not** paste raw `Moonlight.conf`, Wi-Fi SSIDs/BSSIDs, IPs, `ps aux`, or unredacted `dmesg` logs.
