# Privacy Policy & Design Ethos

`thinkpad-opt` is built for end users who care about privacy, transparency, and control.

## What `thinkpad-opt` Does **Not** Do
- **Zero telemetry, analytics, or crash reporting:** The tool never phones home or sends data to any server.
- **Zero network calls during audits:** `thinkpad-opt audit` and `thinkpad-opt report` run strictly locally and read-only.
  - The only network activity occurs in `thinkpad-opt benchmark` (local default-gateway ICMP `ping` to measure LAN jitter) and when you explicitly run `sudo thinkpad-opt apply --execute` (which runs standard `apt-get install` for packages you approved).
- **Never reads sensitive personal credentials or hardware serials:** It does not read DMI serial numbers, Wi-Fi PSKs, Tailscale keys, SSH keys, browser cookies/history, or Moonlight certificates/pairing keys.

## Sharing Reports Safely
- **`thinkpad-opt report`** produces a clean, copy-paste-ready Markdown table for GitHub Issues or community forums with personal details redacted.
- **`thinkpad-opt audit --json`** redacts personal/unique fields **by default** (`target_user`, `target_home`, Firefox profile ID, Moonlight config path, root partition UUID, custom swap paths, and any `/home/<user>` paths inside action descriptions). Use `--raw` only for local debugging.
- **Local backups are owner-only (`0700`):** Backup directories created under `/var/backups/thinkpad-opt/` or `~/.local/share/thinkpad-opt/backups/` (which may contain `/etc/fstab` or `Moonlight.conf`) are restricted to mode `0700`.

## Before Posting an Issue Online
Please **do not** attach:
- Raw `Moonlight.conf` (contains host IPs, MAC addresses, and pairing info)
- Raw `nmcli` / `iwconfig` output (contains Wi-Fi SSIDs and router BSSIDs)
- Unredacted `ps aux` or `dmesg` logs (may contain URLs, tokens, or hardware serials)
- Output from `thinkpad-opt audit --json --raw`
