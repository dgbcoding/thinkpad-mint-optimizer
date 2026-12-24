# Safety Guarantees & Rollback

`thinkpad-opt` is designed so you can inspect every action before anything touches your system and revert cleanly if you dislike any change.

## Built-In Safety Layers

1. **Read-only audit by default:** `./thinkpad-opt audit` and `./thinkpad-opt benchmark` never modify system or user configuration files.
2. **Dry-run apply by default:** Running `thinkpad-opt apply` without `--execute` only prints the plan (files to write, commands to run, risk level, and why each rule triggered).
3. **Automatic hardware guards:**
   - Never disables `switcheroo-control` on dual-GPU machines.
   - Never disables `lvm2-monitor` / `dm-event` / `lvm2-lvmpolld` on LUKS, LVM, or RAID setups.
   - Never disables `NetworkManager-wait-online` when remote mounts (`nfs`, `cifs`, `_netdev`) exist in `/etc/fstab`.
   - Never disables `ModemManager` if a cellular WWAN modem is detected via `lsusb`.
   - Never disables AV1 if `vainfo` reports `VAProfileAV1` or if `vainfo` is unavailable.
   - Never runs `thermald` on AMD CPUs.
   - Automatically adds detected USB fingerprint readers (`06cb:*`, `27c6:*`, `04f3:*`, `2808:*`, `138a:*`) to TLP's `USB_DENYLIST` and protects Bluetooth (`USB_EXCLUDE_BTUSB=1`) and audio (`USB_EXCLUDE_AUDIO=1`).
4. **Config backups & Timeshift snapshot:**
   - Every overwritten file is copied into `/var/backups/thinkpad-opt/<timestamp>/files/` (root runs) or `~/.local/share/thinkpad-opt/backups/<timestamp>/files/` (user runs) before modification.
   - When `timeshift` is installed and root rules are executed, a Timeshift snapshot (`Pre thinkpad-opt apply`) is created automatically before changes begin (use `--no-timeshift` only if you already have a fresh snapshot).
5. **`/etc/fstab` verification guard:**
   - After adding `noatime` to `/`, `thinkpad-opt` runs `findmnt --verify`. If validation reports any error, the original `/etc/fstab` backup is restored immediately and execution aborts.
6. **Generated rollback script:**
   - Every `--execute` run produces a tailored `rollback.sh` inside its backup directory.

## How to Roll Back

```bash
# Preview the latest rollback script (dry-run default)
thinkpad-opt rollback

# Execute the latest rollback script
sudo thinkpad-opt rollback --execute

# Or target a specific backup directory
sudo thinkpad-opt rollback --backup-dir /var/backups/thinkpad-opt/<timestamp> --execute
```

For a full OS-level restore (including pruned old kernels):
```bash
sudo timeshift --list
sudo timeshift --restore
```
