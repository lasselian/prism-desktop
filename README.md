<h1 align="center">Prism Desktop for Home Assistant</h1>

<p align="center">
  A Home Assistant desktop app for Windows, Linux and macOS.<br>
  It sits in the system tray and opens your dashboard with one click.<br>
  Built with Python and Qt. Uses about 150 MB of memory on Linux.
</p>

<p align="center">
  <a href="https://github.com/lasselian/prism-desktop/releases/latest"><img src="docs/images/readme/download-windows.png" width="188" alt="Download Prism Desktop for Windows"></a>
  <a href="https://github.com/lasselian/prism-desktop/releases/latest"><img src="docs/images/readme/download-linux.png" width="188" alt="Download Prism Desktop for Linux"></a>
  <a href="https://github.com/lasselian/prism-desktop/releases/latest"><img src="docs/images/readme/download-macos.png" width="188" alt="Download Prism Desktop for macOS"></a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: light)" srcset="docs/images/readme/home-assistant-dashboard-light.png">
    <img src="docs/images/2.0/dashboard.png" alt="Prism Desktop showing a Home Assistant dashboard with heating, weather, power use, lights, music, a robot vacuum and a 3D printer">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/lasselian/prism-desktop/releases"><img src="https://img.shields.io/github/v/release/lasselian/prism-desktop" alt="Latest release"></a>
  <a href="https://github.com/lasselian/prism-desktop/actions/workflows/quality.yml"><img src="https://github.com/lasselian/prism-desktop/actions/workflows/quality.yml/badge.svg" alt="Code quality"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="MIT license"></a>
</p>

<p align="center">
  <a href="#control-your-smart-home-from-the-desktop">Devices</a> ·
  <a href="#build-your-own-dashboard">Dashboard</a> ·
  <a href="#connect-your-pc-to-home-assistant">Your PC</a> ·
  <a href="#install">Install</a> ·
  <a href="#help">Help</a>
</p>

<br>

<img src="docs/images/readme/row-tiles.png" alt="Prism tiles for heating, a light, a door lock, a speaker and a CO₂ sensor">

## Control your smart home from the desktop

Click a tile to switch something on or off. Its card has the rest: brightness and color, heating modes, the week's weather, or a button to pause a print. Everything follows Home Assistant live.

<p align="center">
  <img src="docs/images/readme/home-assistant-light-control.gif" width="470" alt="Changing the brightness, warmth and color of a Home Assistant light in Prism Desktop">
</p>

| | What you can put on a tile |
|---|---|
| **Around the house** | Lights, switches, fans, blinds, thermostats |
| **Security** | Locks, alarm panels, cameras |
| **Media and machines** | Media players, robot vacuums, lawn mowers, 3D printers |
| **Readings** | Sensors, weather, sun |
| **Automation** | Scenes, scripts, automations, buttons, numbers |

Need something that isn't on your dashboard? Press <kbd>Ctrl</kbd>+<kbd>K</kbd> (<kbd>Cmd</kbd>+<kbd>K</kbd> on a Mac) while Prism is open and search for it.

<br>

<img src="docs/images/readme/row-look.png" alt="Prism tiles in purple, pink and green next to a gauge and a water tank level">

## Build your own dashboard

Press **+**, search for a device and save. There is no YAML to write. Drag tiles where you want them, and pull a corner to make one larger. Larger tiles show more, like a dial or the last 24 hours.

<table>
  <tr>
    <td width="50%"><img src="docs/images/readme/home-assistant-add-tile.gif" alt="Searching for a thermostat and adding it as a tile"></td>
    <td width="50%"><img src="docs/images/readme/home-assistant-arrange-dashboard.gif" alt="Dragging a light to another place and making two tiles larger"></td>
  </tr>
  <tr>
    <td align="center">Add a tile</td>
    <td align="center">Move and resize</td>
  </tr>
</table>

Sensors come in five styles, in the dark and the light theme:

<img src="docs/images/2.0/sensor-styles.png" alt="Home Assistant sensors shown as a number, a gauge, a bar, a lit edge and a 24-hour line">

You can also give tiles their own color and icon, spread them over several pages, and choose what runs around the edge when the window opens:

<p align="center">
  <img src="docs/images/2.0/border-effects.gif" width="560" alt="Four border effects: Shooting Star, Silver Thread, Lunar Halo and Fire Opal">
</p>

If you liked how Prism looked before 2.0, choose **Classic** under *Settings > Appearance > Design*.

<br>

<img src="docs/images/readme/row-computer.png" alt="Prism tiles for a PC's processor, memory and disk, next to a switch for the PC and an unlocked front door">

## Connect your PC to Home Assistant

Prism adds your computer to Home Assistant as a device, so automations can use it.

- Send notifications from Home Assistant to your desktop.
- Use the PC's own sensors: processor, memory, disk, battery, and whether the screen is locked.
- Let Home Assistant shut down, restart, sleep, hibernate or lock the PC. Each of these is off until you turn it on under *Settings > Power control*.
- Talk or type to Assist, Home Assistant's voice assistant. It's in beta and off until you turn it on under *Settings > Assist (beta)*.

### Cameras in a floating window

Right-click a camera tile, or a 3D printer tile with a camera, and choose *Picture in picture*. The camera stays on top of your other windows, also when the dashboard is closed. Drag it to move it, or pull a corner to resize it. It doesn't take the focus from what you're typing in.

<p align="center">
  <img src="docs/images/1.9/camera-pip-from-home-assistant.png" width="620" alt="A doorbell camera from Home Assistant in a small window on top of a text editor">
</p>

<details>
<summary><b>Open a camera from an automation</b>, for example when the doorbell rings</summary>

<br>

Send a command through the Prism device's notify service:

```yaml
action: notify.mobile_app_<device>
data:
  message: command_camera_pip
  title: Front door        # optional window name
  data:
    entity_id: camera.front_door
    duration: 30           # optional: close after this many seconds
```

The camera doesn't need a tile. Without a `title`, the window gets the name of the camera's tile, or the name it has in Home Assistant.

Without a `duration`, or with `0`, the window stays open until you close it. The longest is 24 hours. Sending the command again restarts a running countdown, or cancels it if the new command has no `duration`. It never adds a countdown to a window that is already staying open.

To close it early:

```yaml
action: notify.mobile_app_<device>
data:
  message: command_camera_pip_close
  data:
    entity_id: camera.front_door   # optional: leave out to close all camera windows
```

Prism has to be running and connected to receive these. Cameras without an MJPEG stream update about twice a second.

</details>

<details>
<summary><b>KDE Plasma:</b> keep the camera above fullscreen video</summary>

<br>

KWin puts a focused fullscreen window above every other window. To keep the camera on top, add a window rule:

1. Open *System Settings > Window Management > Window Rules* and choose *Add New*.
2. Use *Add Property* to add *Window role*. Set it to *Exact Match* and `prism-camera-pip`.
3. Use *Add Property* again to add *Layer*. Set it to *Force* and *Popup*, and click *Apply*.

</details>

<br>

<img src="docs/images/readme/row-install.png" alt="Prism tiles for cooling, a fan, blinds, a 3D printer and a robot vacuum">

## Install

Get the file for your system from the [latest release](https://github.com/lasselian/prism-desktop/releases/latest). When Prism starts, press **Connect to Home Assistant** and sign in with your browser. You don't need to create a token.

### Windows

Run `PrismDesktopSetup.exe`, or `PrismDesktopSetup-arm64.exe` if your PC has an Arm processor (Windows on Arm). It can also start Prism together with Windows.

### Linux

```bash
chmod +x PrismDesktop-x86_64.AppImage
./PrismDesktop-x86_64.AppImage
```

Ubuntu 22.04 and newer also need `sudo apt install libfuse2`.

<details>
<summary><b>Tray icon and shortcuts on GNOME and KDE</b></summary>

<br>

**GNOME** has no system tray of its own. Install *AppIndicator and KStatusNotifierItem Support* with Extension Manager. On Wayland, make a keyboard shortcut in the system settings that runs this command:

```bash
/path/to/PrismDesktop-x86_64.AppImage --toggle
```

Shortcuts for single tiles don't work on GNOME with Wayland.

**KDE Plasma** needs no setup for the tray or for the shortcut that opens Prism. Shortcuts for single tiles don't work there.

</details>

<details>
<summary><b>Nix</b></summary>

<br>

Run it without installing:

```bash
nix run github:lasselian/prism-desktop
```

Or add it to your profile:

```bash
nix profile add github:lasselian/prism-desktop#default
```

</details>

### macOS

Take `arm64` for a Mac with Apple silicon and `x86_64` for an Intel Mac. Open the `.dmg` and drag Prism to *Applications*. The app isn't signed with a paid Apple certificate, so macOS stops it the first time. This command lets it through:

```bash
xattr -cr /Applications/PrismDesktop.app
```

You can also right-click the app, choose *Open*, and then *Open* again. Prism then sits in the menu bar, near the clock.

<details>
<summary><b>Keyboard shortcuts and your token on macOS</b></summary>

<br>

**Shortcuts:** open *System Settings > Privacy & Security > Accessibility* and turn on PrismDesktop, or add it with **+**.

**Token:** the macOS Keychain isn't used, because the app's signature changes with every update and the Keychain would ask for your password each time. Your Home Assistant token is stored in an encrypted file tied to this Mac instead. That protects the stored token, but less well than the Keychain would: other software running under your user account could get at it.

</details>

### From source

You need Python 3.11 or newer.

```bash
git clone https://github.com/lasselian/prism-desktop.git
cd prism-desktop
pip install -r requirements.txt
python main.py
```

To make your own installer, AppImage or `.dmg`, see [Building](docs/building.md).

<br>

<img src="docs/images/readme/row-help.png" alt="Prism tiles for an alarm, a scene, the sunset, the weather and power use">

## Help

### Prism doesn't find Home Assistant

Type the address you use in your browser. You can also enter an address and a long-lived access token yourself under *Settings > Home Assistant*. A second address for when you're away goes in *Fallback URL*.

### Shortcuts and window position

The shortcut that opens Prism is under *Settings > Shortcuts*. A tile gets its own shortcut in the tile editor.

To move the window, turn on *Settings > Appearance > Movable window* and drag the dashboard by its edge. *Reset window position* in the tray menu puts it back.

### WS Error: 400 – Duplicate 'Server' header found

Your reverse proxy adds a second `Server` header. In Caddy, add `header_up -Server` to the `reverse_proxy` block. Other proxies have a similar setting.

For anything else, look through the [issues](https://github.com/lasselian/prism-desktop/issues) or open a new one.

## Contributing

Bug reports, translations and pull requests are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md). Prism is translated into 17 languages, and corrections from native speakers help a lot.

If you want to know how it works inside, read about the [architecture](docs/ARCHITECTURE.md), the [differences between systems](docs/platforms.md) and [Assist](docs/assist.md). Please report security problems privately, as described in [SECURITY.md](SECURITY.md).

Prism Desktop is open source under the [MIT license](LICENSE).
