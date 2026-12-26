# Changelog

## Unreleased

### Choose your design

- Prism has a new design, and the old one is still there: choose **New** or **Classic** under Settings > Appearance > Design. Changing it takes a restart.
- After updating you keep the look you know, and Prism asks once whether you want to try the new one. New installs start with the new design.

### Clearer tiles

- Every tile now says what its device is doing in words, under its name: *On*, *Closed*, *Heating to 21.5°*, *Unlocked*, *Docked*. Names are written the way you typed them, no longer in capitals.
- Colour now means something. A light, switch or fan that is on has the colour you chose; red needs attention, such as an unlocked door or a stuck vacuum; orange is heating and blue-green is cooling. Everything else is a calm grey. Blinds, scenes, locked doors, number tiles and thermostats that aren't heating are no longer filled with colour; the colour you chose for them still shows in their controls.
- A thermostat tile shows the temperature in the room, and what the thermostat is doing about it.
- Door and window sensors say *Open* and *Closed* instead of *on* and *off*. You can choose an icon for a sensor tile. Numbers never show more decimals than Home Assistant sent.
- Icons are the same size on every tile, large or small. They are grey on a tile that is off, so the ones that are on stand out.
- White text on a coloured tile is always readable: a light colour is made a little darker, and a pale one gets dark text.
- 3D printer, media player, camera, sun, weather, number and gauge tiles have the same layout as the others: the icon on top, the name and what it is doing below. A camera picture or album art fills the tile, darker behind the text.
- A 3D printer tile shows its name in every size, *Printing · 42%* with a line that fills up, and the nozzle and bed temperatures in full. It is red when the printer reports an error.
- Number tiles that are larger than 1x1 have **-** and **+** buttons you can see. Before, two arrows appeared only when the mouse was over the tile.
- A speaker that isn't playing is grey. Its song comes before the artist, so a long band name no longer hides the title.

### Larger tiles show more

- A weather tile of 2x2 or larger has a picture of the weather outside next to the temperature: sun, clouds, rain, snow, fog, wind, lightning or a clear night. Click it for the coming days.
- A thermostat tile of 2x2 or larger has a dial in the corner, filled to the temperature in the room and with a dot at the temperature you set. The sun tile shows the time of the next sunset or sunrise.
- A sensor's icon, value and name are in the same place whatever its display style is. The style adds one drawing: a dial in the corner, a line above the value, or the tile's own edge, lit up to the level. A sensor without a number has no drawing.
- New display style **24-hour line**: how the sensor went since yesterday, with a dot for now. For a meter, such as one in kWh, it shows the use in each hour. It needs a sensor that Home Assistant keeps statistics for.
- The unit after a large number is small and grey: 742 W, 12.8 kWh.
- Sensors, number tiles, 3D printers, lights, blinds and fans have their value in large type on tiles that are two rows tall. A light also says how bright it is, a blind how far it is open and a fan how fast it runs, from 2x1 up.
- Robot vacuums and lawn mowers show their battery on wide tiles, if Home Assistant still reports it with the vacuum or mower itself. Newer versions often have a separate battery sensor instead, which can be a tile of its own.

### New cards

- The cards that open from a tile (thermostat, weather, light, volume, 3D printer, camera, vacuum, mower and alarm) have the same look as the tiles: icon, name and what the device is doing at the top, and buttons with words on them. They are readable in the light theme and mirrored in Hebrew and Arabic.
- On the thermostat card, **-**, the temperature and **+** are one control that stays in place while you press, and every mode and fan speed is one press away.
- The thermostat card shows the temperature in the room next to the one you set, and has only the modes and fan speeds your device has. Before, it showed fan speeds on radiators too.
- A thermostat with a lowest and a highest temperature shows both, and **-** and **+** move them together. Before, the card showed 20° and sent a single temperature.
- The weather card opens at once instead of after the forecast has been fetched. It shows up to seven days with the chance of rain, and the names of the days are in your language.
- **Pause** and **Stop** on the 3D printer card are there only while there is a print to pause or stop.
- The camera on the 3D printer card has the whole height of the card. When nothing is printing, the nozzle and bed temperatures are in large type.
- A card or slider opened from a tall tile is as tall as the tile. It used to leave a black hole below it.

### One look for the whole app

- Four new border effects under Settings > Appearance: **Shooting Star**, **Silver Thread**, **Lunar Halo** and **Fire Opal**. They play once, and all but Fire Opal start where you pressed.
- Settings, the tile editor, quick search, Assist, menus and notices have the same buttons, fields, corners and text sizes as the tiles. Blue marks the main button and what is chosen, and buttons react to the mouse.
- Texts say *tile* and *device* everywhere, and no text is in capitals any more.
- All 16 translations are complete again. Before, up to 79 texts were in English.
- **Esc** goes back one step: out of the alarm code, out of a card, out of Settings, and then it closes the window. As with **Cancel**, changes in Settings that you didn't save are dropped.
- **Page Up** and **Page Down** switch pages, an alarm code can be typed on the keyboard, and with **Tab** you can see which button is chosen.
- Animations follow one rhythm. If you turned animations off in Windows, macOS, KDE or GNOME, Prism doesn't show them either.
- Gauges and bars glide to a new reading.
- Prism asks before it removes a tile, and tells you when Home Assistant refuses what you asked for.
- Tiles in the old standard blue get the new one, the same as the rest of the app.

### Sign in with your browser

- The first time, the dashboard shows one button: **Connect to Home Assistant**. Press it, sign in in your browser, and Prism is connected. There is no token to create or copy.
- Prism looks for Home Assistant at `homeassistant.local`. If it isn't there, type the address you use in your browser.
- Prism creates its own token, named *Prism Desktop* with the computer's name and the time. It is stored as before, and you can remove it in your Home Assistant profile under *Security*.
- The walkthrough now starts once you are connected. You can still enter an address and a token under *Settings*, and nothing changes if you are already connected.

### Easier to add a tile

- Press **+** and search for the device. Prism picks the right type and name, and the tile uses the icon it has in Home Assistant. Change the name or colour if you like, and press **Save**.
- Everything else, such as the type, display style and shortcut, is under **More options**. A 3D printer or *Pin Window* tile has its own button below the list.
- Button entities (`button`) can now be tiles. Tiles for `input_button` helpers did nothing when pressed; now they press the button.

### Fixes

- The window no longer disappears when it gets the focus on GNOME with the Blur my Shell extension set to blur app windows, and Glass UI off.
- *Show dashboard* in the tray menu no longer closes a window that is already open.
- A new tile no longer starts with the shortcut, display style and other settings of the tile you edited last.
- A keyboard shortcut or quick search can no longer unlock a door. They still lock it; to unlock, hold the lock's tile on the dashboard. Before, one key press was enough.
- An unlocked door now shows an open padlock on a red tile. Before, it showed a closed padlock. A lock whose state isn't known shows a question mark.
- Tiles whose device is offline have their own look, a dashed outline and the word *Offline*, instead of looking switched off. All tiles show it while Prism can't reach Home Assistant.
- Scripts, automations and closed blinds, and rain, pouring rain and snow on Linux, show the right icon.
- Settings and the tile editor scroll when they don't fit on the screen. On a small laptop screen, *Open on startup* was out of reach.
- Leaving Settings with **Cancel** drops the changes you didn't save. Before, they still showed the next time you opened Settings.
- A shortcut recorded in Settings is saved right away, without pressing **Save**.
- The tile editor says "Edit tile" when you edit one, and its switches can be read in the light theme.
- A weather tile shows the right wind speed when Home Assistant doesn't report it in km/h.
- The forecast shows the right day when Home Assistant sends its times in UTC. Before, every day could be one off.
- A temperature you set just before closing the thermostat card is no longer lost.
- A notice that appears no longer closes the card you have open.

## 1.9.2

### Start in the tray

- Prism now starts in the tray instead of opening the dashboard every time. Open it from the tray icon or the shortcut. This also fixes the dashboard popping up when Prism starts with Windows (#128).
- The dashboard still opens on the first start after installing, until you finish the welcome walkthrough.
- New option, off by default: *Settings > Appearance > Open on startup* opens the dashboard every time Prism starts, as before.
- On a desktop without a tray, such as GNOME without the AppIndicator extension, the dashboard still opens when Prism starts, so you can reach it.
- Restarting Prism with **Restart now** after changing Glass UI brings the dashboard back open.
- Thanks to @georgmangold-prog for the idea.

## 1.9.1

### Movable window

- New option, off by default: *Settings > Appearance > Movable window*. With it on, move the dashboard anywhere, on any screen: drag it by its right edge, or by the top or bottom edge you don't resize it from. It reopens where you left it, including after a restart. If that screen is unplugged, it goes back next to the tray until the screen returns.
- While it is on, the tray menu has a **Reset window position** item that puts the dashboard back next to the tray. Turning the option off does the same.
- Together with *Always on top* or a *Pin Window* tile, the dashboard works as a desktop widget that stays where you put it.
- With Glass UI on GNOME, the dashboard stays next to the tray: it can't be moved there.
- Thanks to @aubierr for this feature.

### Power control on the PC's device page

- Every remote command turned on under Settings > Power Control (shut down, restart, sleep, hibernate, lock) now gets a button on the PC's device page in Home Assistant, next to the power switch. Pressing it sends the command to the PC.
- Turning a command off only disables its button, so its history and the automations that use it are kept; turning it on again enables it. Prism never deletes a button.
- The PC power switch now shows on the PC's device page too, under *Controls*, instead of only among the helpers. If you created the switch with an earlier version, click the button under Settings > Power Control again to link it.
- Thanks to @aubierr for the buttons and the link.

### Fixes

- With Glass UI on GNOME, dragging a tile to a new place no longer closes the dashboard.
- On Linux, the dashboard window now has a title, so X11 tools that look windows up by name can find it. Without it, the AppImage catalog's test reported that Prism opened no window.

## 1.9

### Glass UI on GNOME

![The Prism dashboard with frosted Glass UI on GNOME](https://raw.githubusercontent.com/lasselian/prism-desktop/1.9/docs/images/1.9/glass-ui-gnome.png)

- Glass UI now works on GNOME 51+ (Wayland) using Mutter's native `ext-background-effect-v1` background blur, with frosted glass behind the dashboard, settings, editor, and Assist chat.
- Switching Glass UI on or off on GNOME switches between native Wayland and XWayland on restart, with a one-click Restart button in the notification drawer.
- The dashboard anchors to the tray corner with smooth fade-in and fade-out transitions, works cleanly alongside GNOME Shell extensions such as Blur my Shell, and camera picture-in-picture windows can be dragged and resized natively on Wayland.
- GNOME doesn't let native Wayland apps stay on top, so with Glass UI on, a pinned dashboard and camera picture-in-picture windows can go behind other windows. Settings says so under the Glass UI toggle.

### Glass UI on KDE Plasma

- Glass UI now works on KDE Plasma, on both X11 and Wayland, using KWin's own blur effect behind the dashboard. The toggle appears when KWin's Blur desktop effect is enabled when Prism starts, and turning Glass UI on or off applies immediately, without a restart.

### Fallback URL

- Settings > Home Assistant has a new optional **Fallback URL**. When the main URL can't be reached, for example when your laptop leaves home, Prism connects through the fallback instead, and tries the main URL first again on every reconnect. If an address rejects the token, for example another server answering at the main URL on a different network, Prism skips it for 10 minutes before trying it again. Both must point to the same Home Assistant and use the same token.
- A connection that went dead after a network change is now noticed within about 45 seconds, so Prism reconnects on its own.

### Entity quick search

![Entity quick search opened with Ctrl+K, filtering and triggering an entity](https://raw.githubusercontent.com/lasselian/prism-desktop/1.9/docs/images/1.9/quick-search.gif)

- Press **Ctrl+K** while the dashboard is open to search all your Home Assistant entities and trigger one without giving it a tile. Lights, switches, fans and similar toggle; scenes, scripts and buttons run; automations trigger; locks, covers, media players, vacuums and mowers do their usual tile action; cameras open in picture-in-picture.
- Use the arrow keys to pick a result and Enter to trigger it. Shift+Enter triggers it and keeps the search open, and Esc closes it.
- Change or turn off the shortcut under Settings > Shortcuts. It only works while the dashboard is focused.

### Camera picture-in-picture from Home Assistant

![A camera picture-in-picture window opened by a Home Assistant automation](https://raw.githubusercontent.com/lasselian/prism-desktop/1.9/docs/images/1.9/camera-pip-from-home-assistant.png)

- A Home Assistant automation can now pop up a camera on your desktop, for example when the doorbell rings or motion is detected. Send `command_camera_pip` with the camera's `entity_id` through the Prism device's notify service, with an optional window title and a `duration` in seconds after which the window closes. `command_camera_pip_close` closes one camera window, or all of them. The camera doesn't need a tile on the dashboard, and the window opens without taking focus from what you're doing. The README has examples.

### PC power control

![The Power Control page in Prism settings](https://raw.githubusercontent.com/lasselian/prism-desktop/1.9/docs/images/1.9/power-control.png)

- Home Assistant can now shut down, restart, sleep, hibernate or lock this PC (hibernate is not available on macOS). Every command is off until you turn it on under Settings > Power Control.
- A button there creates an on/off switch for the PC in Home Assistant. "On" uses Wake-on-LAN, "off" shuts the PC down, and creating the switch turns on remote shutdown and the "logged in" sensor the switch reads its state from. If a command fails, or the PC wakes up again, Home Assistant sees the PC as logged in again. So does a shutdown or restart that something cancelled, such as an app with unsaved work, after three minutes.
- The switch always reads this PC's own "logged in" sensor, even when Home Assistant still has an old one from an earlier registration of the same PC.
- On macOS, lock works without any extra permission. Turning on shut down, restart or lock asks macOS for the permission it needs right away, while you're at the screen to answer, instead of when the first command arrives. If macOS refuses, Settings shows where to allow it.
- On Linux, if the system refuses the first command for an action, Prism tries the next one. For example, it locks with `xdg-screensaver` when `loginctl` can't lock the session.
- The Power Control settings are translated into every language Prism supports.

### Notifications

- The first-run walkthrough now appears in the notification drawer inside the dashboard, like every other message, instead of in a separate floating window. If you close the dashboard part-way through it carries on from the same page, and opening Settings ends it.

### Fixes

- Changing the Home Assistant URL, for example from an IP address to a hostname, no longer registers this PC with Home Assistant a second time. The duplicate device could take over notifications and commands meant for this PC. Prism now keeps its registration whenever the token stays the same, because a token only works on the Home Assistant that issued it.
- Error handling now catches only the errors it expects, so a real bug is no longer silently ignored. Unexpected errors in the Home Assistant connection, the updater and the connection test now leave a traceback in `prism.log`. Thanks to @aubierr, who made this change first in their fork, `aubierr/prism-desktop`.
- The shortcut and icon code now logs to `prism.log` instead of printing to a console that packaged builds don't have. Thanks to @aubierr, who made this change first in their fork, `aubierr/prism-desktop`.

### Security

- The auto-updater now requires the release's `SHA256SUMS` file. A release without it is refused, instead of being installed unchecked. Thanks to @aubierr, who made this change first in their fork, `aubierr/prism-desktop`.
- On Windows, when the Credential Manager can't be used, the token file is now encrypted with your Windows account (DPAPI) instead of a key derived from the machine ID. An existing token file is converted the next time Prism reads it. Thanks to @aubierr, who made this change first in their fork, `aubierr/prism-desktop`.

## 1.8.2

### Notifications

- Messages now appear inside the dashboard instead of in a separate bar beside it. The dashboard smoothly grows a strip on the side away from the tray, the message slides out into it, and the dashboard shrinks back when it's gone. Nothing else moves: tiles and buttons stay where they are on screen.
- If the screen has no room for the dashboard to grow, the message floats over the bottom of the dashboard instead.
- Each message has an icon and colour for its type (info, success, warning, error). A thin line along the bottom shows how long it stays. Hovering pauses it, and moving away resumes it.
- Messages queue instead of replacing each other, and a message no longer disappears because a question was showing. Back-to-back messages swap in place without the dashboard shrinking in between. Update progress, then the result, update one card in place.
- Questions have clear buttons ("Remove" / "Cancel", "Install" / "Not now") instead of Yes/No, and wait 20 seconds instead of 5 before counting as "no".
- Messages that arrive while the dashboard is closed wait until you next open it. If a shortcut triggers a button that is unavailable while the dashboard is closed, you get a system notification instead.
- A message no longer closes an open control panel, such as a dimmer.
- "Updated to …" links to what's new. The GeoClue message can copy the install command.

### Fixes

- On macOS, the camera picture-in-picture window no longer changes shape when you double-click or drag near its edge. That cropped or stretched the picture. Thanks @HomeRiz (#91).
- On macOS, the close button, camera name and resize handle of the picture-in-picture window now show while another app is in front. Thanks @HomeRiz (#91).
- Removing a camera tile, or pointing it at another camera, now closes its picture-in-picture window. It kept playing before.

### Security

- `prism.log` no longer contains your GPS coordinates when Prism gets a location fix, only how accurate it is.

## 1.8.1

### Fixes

- Updating from inside Prism on Windows works again. The update closed Prism without installing anything or reopening it, because the installer stopped itself along with the app.
- If a silent Windows update ever fails, the installer now leaves `update-installer.log` next to your config.

## 1.8

### Camera picture-in-picture

- New: pop a camera out into a floating window that stays on top and keeps playing while the dashboard is closed. Right-click a camera or 3D printer tile and choose "Picture in picture", or use the new button in the camera view.
- The window never takes focus, so you can keep typing in another app while you move or resize it. It snaps to screen edges, keeps the camera's shape when resized, and remembers its position for each camera.
- On KDE Plasma it hides behind fullscreen windows unless you add a window rule; the README explains how.

### Assist (beta)

- Typed messages now go through your preferred Assist pipeline, the same as voice, so they reach the same conversation agent (for example an LLM agent) and share one conversation.
- Replies from agents that stream now appear as they are written.
- When the agent asks a follow-up question by voice, the mic re-opens after the reply has been spoken.
- "Couldn't understand that" replies are shown as soft warnings, and "didn't catch that" is a status message instead of an error bubble. A request that stalls now times out with a clear message.
- A reply from a closed or stopped request can no longer appear in the next conversation.
- The chat follows the light theme and your accent colour.
- New: a typing indicator while Home Assistant thinks, a mic level halo while listening, and one button that switches between talk, send and stop.
- New: a "new conversation" button, an empty-state hint, and Up/Down history for typed messages.
- Esc now stops listening, a running request or speech, one at a time, before it closes the popup.
- New setting: "Speak replies" turns off spoken replies to voice requests.

### Fixes

- `--toggle` and `--assist` now reach the running app on Windows, where they previously found no instance.
- Windows notifications now show Prism under its own name and icon in the Windows notification settings. The app id was never registered before. Thanks @HomeRiz (#71).
- On large media tiles with album art, the label's frosted background now shows the part of the art that is behind it.
- An empty or relative `XDG_CONFIG_HOME` (or an empty `APPDATA` on Windows) no longer puts the config in the folder Prism was started from.
- Media tiles keep the same generated background for a track after a restart.
- The Linux AppImage now starts on older distributions such as Ubuntu 22.04 and 24.04 and Debian 12. 1.7 needed glibc 2.44 and only ran on very new systems.

### Security

- Only your own user account can send commands such as `--toggle` to a running Prism.
- The flag that triggers the post-update check now lives next to your config instead of the shared temp folder.
- Raised minimum dependency versions so source installs don't pull in releases with known vulnerabilities. Running from source now needs Python 3.11 or newer.
- Updated the workflow actions.
- The icon list download requires TLS 1.2 or newer explicitly, instead of relying on the Python version's defaults.

## Earlier releases

Release notes for 1.7 and earlier are on the [releases page](https://github.com/lasselian/prism-desktop/releases):

- [1.7](https://github.com/lasselian/prism-desktop/releases/tag/1.7) (2026-11-16)
- [1.6](https://github.com/lasselian/prism-desktop/releases/tag/1.6) (2026-09-23)
- [1.5.5](https://github.com/lasselian/prism-desktop/releases/tag/1.5.5) (2026-07-19)
- [1.5.4](https://github.com/lasselian/prism-desktop/releases/tag/1.5.4) (2026-06-09)
- [1.5.3](https://github.com/lasselian/prism-desktop/releases/tag/1.5.3) (2026-05-22)
- [1.5.2](https://github.com/lasselian/prism-desktop/releases/tag/1.5.2) (2026-05-19)
- [1.5.1](https://github.com/lasselian/prism-desktop/releases/tag/1.5.1) (2026-05-12)
- [1.5](https://github.com/lasselian/prism-desktop/releases/tag/1.5) (2026-04-28)
- [1.4.4](https://github.com/lasselian/prism-desktop/releases/tag/1.4.4) (2026-04-07)
- [1.4.3](https://github.com/lasselian/prism-desktop/releases/tag/1.4.3) (2026-04-03)
- [1.4.2](https://github.com/lasselian/prism-desktop/releases/tag/1.4.2) (2026-03-19)
- [1.4.1](https://github.com/lasselian/prism-desktop/releases/tag/1.4.1) (2026-03-13)
- [1.4](https://github.com/lasselian/prism-desktop/releases/tag/1.4) (2026-03-12)
- [1.3.2](https://github.com/lasselian/prism-desktop/releases/tag/1.3.2) (2026-03-03)
- [1.3.1](https://github.com/lasselian/prism-desktop/releases/tag/1.3.1) (2026-03-03)
- [1.3](https://github.com/lasselian/prism-desktop/releases/tag/1.3) (2026-02-28)
- [1.2](https://github.com/lasselian/prism-desktop/releases/tag/1.2) (2026-02-10)
- [1.1](https://github.com/lasselian/prism-desktop/releases/tag/1.1) (2026-02-03)
- [1.0](https://github.com/lasselian/prism-desktop/releases/tag/release) (2026-02-01)
