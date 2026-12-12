# SIGINT Plymouth Boot Splash and System Wallpaper

Pre-rendered 800x480 artwork and Plymouth `script` theme for the SpecFive Nomad 2 Recon panel.

## Shipped assets and SHA-256 digests

| File | Size | SHA-256 |
| --- | --- | --- |
| `deploy/desktop/plymouth/sigint/splash.png` | 800x480 | `1dd3a1da6892bdca04208204a017b1a5bd1beb4d1113180f4b4a4290d5f93f20` |
| `deploy/desktop/boot-theme-wallpaper.png` | 800x480 | `1dd3a1da6892bdca04208204a017b1a5bd1beb4d1113180f4b4a4290d5f93f20` |
| `deploy/desktop/plymouth/sigint/sigint.plymouth` | descriptor | `Name=SIGINT`, `ModuleName=script` |
| `deploy/desktop/plymouth/sigint/sigint.script` | script | centres `splash.png` (scaling to fit smaller displays) and draws a status line in green |

`deploy/desktop/sigint101-wallpaper.png` (800x480, SHA-256 `9d63786958f3808d96434d72315055e0c96ffc36188332f4667f3835c563b23f`) stays unchanged in place. No font binaries (`.ttf`/`.otf`) or generator scripts are committed in this repository.

## Pixel provenance

- **Boot splash (`deploy/desktop/plymouth/sigint/splash.png`, 800x480) and desktop wallpaper (`deploy/desktop/boot-theme-wallpaper.png`, 800x480):**
  - Both pictures share one source and carry identical bytes (`1dd3a1da6892bdca04208204a017b1a5bd1beb4d1113180f4b4a4290d5f93f20`, 800x480 RGB PNG with `IHDR`, `IDAT`, and `IEND` chunks only).
  - Rendered by the uncommitted generator `make_splash.py` (SHA-256 `6d17ebc3f511d1f1b771fcea902ed173d5dc3d2405805fb7030e0bfba649c564`, seed 1917, PT Mono `PTM55F.ttf`/`PTM75F.ttf`, emblem from `deploy/desktop/sigint101-wallpaper.png`): it draws the 1280x720 art, centre-crops with box `(40, 0, 1240, 720)` to 1200x720, then resizes with Lanczos to 800x480 using Pillow 11.1.0 (FreeType 2.13.3).
  - Same layout, seed and random sequence as the earlier 1280x720 source (SHA-256 `c5ae52d62c0ac19d0d9b608434dd307a7fdac9e240493d299a43f68b1e7b7641`), with these differences: horizontal sync tears skip the title and log-line rows, so the title is no longer cut in half; the dead-glyph pass no longer drops title letters, so the title spells WELCOME COMRADE in full; log line 1 uses the D-435 token row with padded dots so `[ OK ]` lines up with the lines below; and glyph rasterization differs slightly with Pillow 11.1.0 / FreeType 2.13.3. The generator asserts that no tear shifts a text row, that every title glyph is drawn, and that every text line fits inside the crop.
  - The picture reads `SIGINT`. `sigint.script` draws a status line in green showing systemd unit names (skipping any text containing `@`, such as template units) and no host name, leaving shutdown splash behaviour unchanged.

## Opt-in deployment and routine provisioning

- **Routine `deploy/provision.sh` (without `--with-boot-theme`):**
  - Installs only the system desktop wallpaper (`deploy/desktop/boot-theme-wallpaper.png`) root-owned, mode `0644`, at `/usr/local/share/sigint101/theme/wallpaper.png`, and applies the user desktop theme (`deploy/desktop/apply-theme.sh`) without writing under `~/.local/share/sigint101`.
  - Prints the skip notice for the boot splash, probes no boot files, and touches neither `/boot/firmware` nor `/etc/plymouth`.
- **Opt-in `deploy/provision.sh --with-boot-theme` (engineering manager approval required):**
  - Preview with `deploy/provision.sh --check --with-boot-theme` (writes nothing and runs no `sudo`, `mkinitramfs`, `plymouth-set-default-theme`, or `sync`).
  - Installs `/usr/share/plymouth/themes/sigint/{sigint.plymouth,sigint.script,splash.png}`, selects `sigint` without `-R`, copies `/etc/initramfs-tools` into the temporary stage directory (leaving `/etc/initramfs-tools` unchanged while keeping existing hooks and settings), ensures one active `vc4` request in the staged `modules` file and writes the comment-only marker `conf/conf.d/sigint101-early-vc4`, builds a staged initramfs with `mkinitramfs -d` (`mkinitramfs -o <staged> -d <staged-conf> $(uname -r)`), verifies required EDID, theme, and early `vc4` members before and after swapping `/boot/firmware/initramfs8`, appends only missing `splash`, `quiet`, and `vt.global_cursor_default=0` tokens to `/boot/firmware/cmdline.txt`, ensures `disable_splash=1` under `[all]` in `/boot/firmware/config.txt` (when not already in effect), and installs the system wallpaper only after the live boot image is verified.
  - Never calls `update-initramfs`, never passes `-R`, never writes root `/boot/initrd.img-*` or `/boot/firmware/initramfs_2712`, and never reboots automatically.

## Prerequisites

- Debian 12 (Bookworm) arm64 with `plymouth` (providing `script.so` and `plymouth-set-default-theme`) and `initramfs-tools-core` (providing `mkinitramfs` and `lsinitramfs`).
- Existing live firmware initramfs `/boot/firmware/initramfs8` already containing the panel EDID member `usr/lib/firmware/edid/nomad-mpi5001.bin` (supplied by the unit's existing initramfs hook).
- Single-line `/boot/firmware/cmdline.txt` pinning both `video=HDMI-A-1:e` and `drm.edid_firmware=HDMI-A-1:edid/nomad-mpi5001.bin`.

## Failure and recovery

- **Pre-flight refusal (no boot files changed):** refuses nonzero if `/boot/firmware/cmdline.txt` lacks either panel pin, if `/boot/firmware/config.txt` sets an active `disable_splash=` to a value other than `1`, or if `/boot/firmware/initramfs8` is unreadable or lacks `usr/lib/firmware/edid/nomad-mpi5001.bin`.
- **Pre-swap backup:** before selecting the theme, copies `/boot/firmware/initramfs8`, `/boot/firmware/cmdline.txt`, `/boot/firmware/config.txt`, and `/etc/plymouth/plymouthd.conf` (or records absence via `plymouthd.conf.absent`) under `/var/backups/sigint101-boot-theme/<timestamp>-<pid>/`.
- **Staged verification and atomic FAT publish:** refuses and restores the prior Plymouth theme selection if staging the private initramfs config or `mkinitramfs` fails, if `lsinitramfs` on the staged archive lacks the exact panel EDID member, `usr/share/plymouth/themes/sigint/sigint.script`, `usr/share/plymouth/themes/sigint/splash.png`, `conf/modules`, `conf/conf.d/sigint101-early-vc4`, or a `vc4.ko` module (`.ko`, `.ko.gz`, `.ko.xz`, or `.ko.zst`) under `lib/modules/$(uname -r)/` or `usr/lib/modules/$(uname -r)/`, or if staging/sync onto the FAT sibling fails before `mv` (never `ln`).
- **Post-swap verification and rollback:** re-lists `/boot/firmware/initramfs8` after `mv` with the same EDID, theme, and early `vc4` checks. If verification fails (or `cmdline.txt` or `config.txt` publication fails), restores the backed-up `initramfs8`, `cmdline.txt`, `config.txt`, and `plymouthd.conf` (or removes `plymouthd.conf` if previously absent) and refuses nonzero.
- **Incomplete rollback:** if restoration cannot be confirmed, keeps the retained backups under `/var/backups/sigint101-boot-theme/` and prints `boot theme rollback incomplete — do not reboot; use the retained backup`. Do not reboot until the retained backup files have been copied back onto `/boot/firmware/initramfs8`, `/boot/firmware/cmdline.txt`, `/boot/firmware/config.txt`, and `/etc/plymouth/plymouthd.conf` and verified with `lsinitramfs`.

## Acceptance

Offline scripted tests run against throwaway roots with faked boot boundaries. On-unit acceptance (cold-boot 800x480 splash and desktop wallpaper after Exit on the reference Recon) belongs to the engineering manager and is not satisfied by offline test runs.
