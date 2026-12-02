# Camera PiP spike: test checklist

Run `tests/spikes/pip_spike.py` on each desktop and tick what holds. It needs
only PyQt6 (on macOS also pyobjc, which `pip install -r requirements.txt`
already brings in through pynput).

```
python tests/spikes/pip_spike.py
```

`tests/` is gitignored, so these two files don't travel through git. Copy
`pip_spike.py` (and this checklist) to the Windows and macOS machines by hand.

A test-pattern window opens bottom-right with a clock that ticks twice a
second. The panel at the bottom shows diagnostics (double-click toggles it).
The line `took focus Nx` counts how often the PiP became the active window.
If it stays at 0, the PiP is not stealing focus.

## Checks (all desktops)

1. **Stays on top**: click into another app (an editor or browser). The PiP stays visible above it.
2. **Keeps updating**: the clock keeps ticking while another app is active (let it run 2+ minutes; on macOS this is the App Nap check).
3. **No focus stealing**: type in an editor, click once on the PiP, then drag it. Keep typing. The text still goes to the editor, and `took focus` stays at 0.
4. **Hover controls**: with another app active, move the mouse over the PiP. The title and x appear.
5. **Move**: drag it around. It follows smoothly, without only jumping at release, and snaps to screen edges.
6. **Resize**: drag each corner. It keeps 16:9, and the opposite corner stays put.
7. **Over fullscreen video**: play a video fullscreen in a browser. The PiP stays above it.
8. **Taskbar/Dock/Alt-Tab**: the PiP has no taskbar button, no Dock icon, and no Alt-Tab/Cmd-Tab entry.
9. **Virtual desktops/Spaces**: switch desktop/Space. Note whether the PiP follows (see expected).
10. **Multi-monitor** (if available): drag to the other screen. It stays sharp, and the diagnostics show the new screen name and scale.
11. **Close**: the x closes it, and the terminal returns.

## Expected per desktop

Key: **V** = verified by running the spike (GNOME on this machine; KDE in
a nested KWin 6.8.3 session). **H** = also checked by hand (GNOME, all 11
checks passed on 2026-11-19). **S** = confirmed from compositor/Qt source
only. **?** = needs a real run.

| Check | Windows | macOS | GNOME | KDE |
|---|---|---|---|---|
| 1 Stays on top | yes (S) | yes (S) | yes (V) | yes (V) |
| 3 No focus stealing | yes (S) | **?** try plain, then `--mac-private` | yes on open and on click (H) | yes on open (V), on click (S) |
| 5 Smooth drag | yes (own drag code) ? | ? | yes (H) | ? |
| 7 Over fullscreen | borderless yes, exclusive-fullscreen games no (S) | yes (S) | yes (V) | **no by default** (V); yes with the window rule below (V) |
| 8 No taskbar entry | yes (S) | yes (S) | yes (V) | SKIP_TASKBAR hint survives KWin (V); Plasma taskbar honours it (S, no Plasma shell ran) |
| 9 Follows desktops | yes, all desktops (S) | yes, all Spaces incl. fullscreen (S) | no, current workspace | no, current desktop |

Open item: both GNOME and KWin mark the PiP `_NET_WM_STATE_DEMANDS_ATTENTION`
when it opens without focus. GNOME Shell ignores that hint for skip-taskbar
windows (S). On KDE it would only make a taskbar entry flash, and the PiP has
none. Still, check that nothing in Plasma (panel, notifications) reacts to it.

On GNOME and KDE, "no focus stealing on click" depends on removing Qt's
`WM_TAKE_FOCUS`. Both window managers only skip focusing a window that has
input off *and* doesn't offer `WM_TAKE_FOCUS`. Compare with `--keep-take-focus`.

## Variations worth trying

- macOS, if check 3 fails: `--mac-private`. If it still fails: `--no-mac-nonactivating`, to compare.
- macOS fullscreen (check 7) only works for an app with no Dock icon. The spike does this itself; `--no-mac-accessory` shows the difference.
- Linux, for comparison: `--keep-take-focus`, `--allow-focus`, `--no-skip-taskbar`.

## KDE: above fullscreen windows

KWin puts the *focused* fullscreen window above "keep above" windows. This
was verified on KWin 6.8.3, and the code is the same in 6.0. To let the PiP
float over it, add a window rule (verified to work):

System Settings > Window Management > Window Rules > Add New
- Window class: `PrismPipSpike` (Exact match). Prism itself will use its own class.
- Add property > Layer: Force, "Popup" (or "On-screen display")

Prism's real PiP window is matched by window role instead: Add Property >
Window role, Exact Match, `prism-camera-pip`; then Layer: Force, Popup. Verified
on KWin 6.8.3 (2026-11-19) with the real CameraPipWindow: above a focused
fullscreen window in both orders, SKIP_TASKBAR and the TAKE_FOCUS removal
kept.

## What to send back

A screenshot of the diagnostics panel, plus the check numbers that did not
behave as expected.
