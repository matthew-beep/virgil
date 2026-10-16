# Central Idle Freeze

Oct 15, 2026 · @Matthew Herradura

`central` (Ubuntu, AMD Ryzen 7 7700X) hard-froze at about 04:45 on Oct 15 while almost completely idle, and needed a power-button restart. The most likely cause is the known Ryzen bug where the CPU locks up in its deepest idle power state. The proposed fix is the kernel setting `processor.max_cstate=5`, applied over SSH; the BIOS is the fallback if it freezes again.

## Symptoms

The Virgil backend crashed on startup with a Postgres connection timeout, and every check pointed to `central` being unreachable:

| Check | Result |
|---|---|
| `tailscale status` | Offline, last seen 1d ago, `rx 0` |
| `tailscale ping central` | 3 of 3 timed out |
| Ping 10.0.0.204 (same LAN) | 0 of 4 replies, no ARP entry |
| Ports 22, 5432, 6333, 8081, 8083 | All unreachable |
| At the machine | Power light on, HDMI shows "no signal" |

The power light reflects the power supply, not the OS, so it stays on through a full kernel freeze.

## Diagnosis

The machine froze while idle, so load, memory and heat are ruled out.

- **Journal (`journalctl -b -1 -e`):** the last entry is a routine cron job at 04:45:01 on Oct 15. There's no error, warning or shutdown message, and the 04:50 job never ran. A log that just stops points to a hard kernel freeze.
- **Out of memory:** `journalctl -b -1 | grep -i oom` matched only containerd's startup config (`restrictOOMScoreAdj`). There were no real OOM events.
- **sysstat (`sar -r/-u/-q -f /var/log/sysstat/sa15`, midnight to 04:40):** steady all night, with nothing changing before the freeze.

| Metric | Value all night |
|---|---|
| Memory used | about 5.6% of about 96 GB |
| CPU idle | about 99.8% |
| Load average (1 min) | 0.00 to 0.30 |

- **CPU:** AMD Ryzen 7 7700X (AM5, Zen 4). The previous boot had been up since Sep 27, about 18 days.

A freeze at idle on a Ryzen is the classic pattern of the deep C-state (CPU sleep state) lockup. A GPU driver bug or failing RAM are the less likely alternatives.

## Fix: limit CPU idle states (over SSH)

Adding `processor.max_cstate=5` to the kernel command line stops the CPU from entering its deepest sleep state. It costs a few watts at idle and doesn't affect performance.

1. Check the current line: `grep GRUB_CMDLINE_LINUX_DEFAULT /etc/default/grub`
2. Edit the file with `sudo nano /etc/default/grub`, and add the setting inside the quotes after anything already there, for example `GRUB_CMDLINE_LINUX_DEFAULT="processor.max_cstate=5"`. Save with Ctrl+O and Enter, then exit with Ctrl+X.
3. Apply it: `sudo update-grub`, then `sudo reboot`.
4. Verify it after about a minute: SSH back in and run `cat /proc/cmdline`. The output should include `processor.max_cstate=5`.

- [ ] Apply the GRUB change on `central`
- [ ] Confirm it shows up in `/proc/cmdline`

## If it freezes again

Go to the BIOS next, which needs a monitor and keyboard on the machine.

1. Reboot into the firmware: `sudo systemctl reboot --firmware-setup`
2. Under Advanced → AMD CBS (names vary by board), set **Global C-state Control** to Disabled. Older Ryzen boards call the equivalent setting **Power Supply Idle Control** → Typical Current Idle.
3. Update the motherboard BIOS, since early AM5 versions had idle-stability bugs.
4. Run a RAM test (MemTest86 from USB) to rule out bad memory.

To see how often it happens, `journalctl --list-boots` shows each boot's time range; a boot with no clean shutdown at its end was a freeze.

## Recovery and open items

After the Oct 15 restart, Postgres (5432), Qdrant (6333) and the LLM (8081) came back, but the embedding service (8083) did not.

- [ ] Restart the embedding service on 8083 (`docker ps -a` or `systemctl status` on `central`)
- [ ] Make the embedding service start on boot so a restart brings everything back
- [ ] Install the 123 pending updates (`sudo apt upgrade`), which include newer kernels
- [ ] Reserve 10.0.0.204 for `central` in the router's DHCP settings
