# Changelog

## 2.1

### Calendar tiles

- Add a calendar from Home Assistant as a tile. It has today's date on its icon and says what comes next: *14:30 Dentist*, *Tomorrow 09:00 Swimming* or *Nothing planned*.
- The tile has its colour while an event is happening, and says until when. Events of whole days, such as holidays, don't colour it.
- On tiles that are two rows tall the time is in large type. From 2x2 the tile also says what comes after that.
- Press the tile for the coming two weeks, day by day.
- Turn on **Day line** when you edit a calendar that is two columns wide or more, and the tile has a line of today with its events and a dot for now.
- Calendar tiles belong to the new design. In Classic they show only an icon and a name.

### Timers, dropdowns, humidifiers, water heaters and people

- A **timer** counts down on its tile, with a line that empties. Press it to start, pause, resume or cancel.
- A **dropdown** (`select` and `input_select`) shows the option that is chosen. Press it for the others.
- A **humidifier** or dehumidifier shows the humidity in the room and what it is on its way to. Press it to set the humidity and choose a mode.
- A **water heater** shows the temperature of the water and what it is set to. Press it to set the temperature and choose a mode.
- A **person** is *Home*, *Away* or in one of your zones, with their picture from Home Assistant.
- A sensor tile for a phone or another tracked device now says *Away* instead of *Not home*.
- These tiles belong to the new design. In Classic they show only an icon and a name.

### Fixes

- Shutting down the PC or putting it to sleep now sets the **Logged In** sensor to `logged-out` in Home Assistant, and waking it sets it back to `logged-in`. Before, only a command sent from Home Assistant did, so the PC showed as logged in while it was off. This needs systemd-logind or elogind on Linux.
- The **Logged In** sensor no longer goes to `logged-out` and straight back every time Prism reconnects, such as after sleep or a Home Assistant restart, which could set off automations.
- In the new design, everything a tile draws now fills up when the dashboard opens and when you change pages: bars, the 24-hour line, the dial of a thermostat, and how bright a light is or how far a blind is open. Before, only the styles **Gauge** and **Perimeter** and the sun did. You can turn it off for a sensor with **Animate on open**, now also in the styles **Bar** and **24-hour line**.
- In the new design, weather has the same icons on Windows, macOS and Linux. Before, Windows and macOS showed their own emoji. The icons on the weather card are now in the style of the picture on a large weather tile.
- In the new design, exceptional weather has a yellow warning sign on the weather card and on a large weather tile.
- In the new design on GNOME, a gauge no longer stays empty when you close the dashboard in its settings, open it again and go back to your tiles.

## 2.0.1

### Fixes

- Prism no longer crashes at start on Linux when the PC's name has changed since you logged in. If the desktop has no X server that Prism can use, it now starts on Wayland alone. Then you can't record shortcuts, and the dashboard may open in the middle of the screen.
- The shortcut for Assist now shows up in KDE's shortcut settings on Wayland, where you choose its keys. KDE asks about it once, the first time Prism starts with Assist on.
- Thanks to @codyjamestechnical for reporting both and testing the fixes (#143).

## 2.0

Prism has a new design. Every tile says in plain words what its device is doing, colour shows what is on and what needs attention, and larger tiles make use of their space. You connect to Home Assistant with one button and your browser, and add a tile by searching for the device. The look you know is still there, as **Classic**.

![The new Prism dashboard: thermostats, weather, sensors, lights, a speaker and a 3D printer](https://raw.githubusercontent.com/lasselian/prism-desktop/2.0/docs/images/2.0/dashboard.png)

### Choose your design

![The same tiles in the New design and in Classic](https://raw.githubusercontent.com/lasselian/prism-desktop/2.0/docs/images/2.0/new-and-classic.png)

- Updating doesn't change how Prism looks. A card shows you a few tiles of the new design and waits until you choose **Try it** or **Not now**. New installs start with the new design.
- Switch between **New** and **Classic** at any time under *Settings > Appearance > Design*. The change takes a restart.
- The tiles, cards, border effects and tile search described below belong to the new design. Signing in with the browser, Arabic and the fixes are in both.

### Tiles you can read at a glance

- Under its name, every tile says what its device is doing: *On*, *Closed*, *Heating to 21.5°*, *Unlocked*, *Docked*. Names are written the way you typed them, no longer in capitals.
- Colour has a meaning. A light, switch or fan that is on has the colour you chose. Heating is orange, cooling is blue-green, and red needs attention, such as an unlocked door or a stuck vacuum. Everything else is a calm grey.
- A thermostat tile can have a colour of your own instead of orange and blue-green: turn on **Custom color** when you edit it, and it has that colour whenever the thermostat is on.
- All tiles share one layout: the icon at the top, in the same size on every tile, and the name and state below. A camera picture or album art fills the tile, darker behind the text.
- Text is readable on every colour. A light colour is made a little darker, and a pale one gets dark text.
- A thermostat tile shows the temperature in the room and what the thermostat is doing about it. Before, it showed only the temperature you had set.
- Door and window sensors say *Open* and *Closed* instead of *on* and *off*.
- A 3D printer tile shows how far the print is, with a line that fills up, and turns red when the printer reports an error.
- A speaker that isn't playing is grey, and the song comes before the artist, so a long band name no longer hides the title.

### Larger tiles show more

- From 2x2, a weather tile has a picture of the weather outside, a thermostat has a dial with a dot at the temperature you set, and the sun tile shows the time of the next sunset or sunrise.
- When the dashboard opens, the weather on a large tile moves for a few seconds: clouds drift, rain and snow fall, and stars twinkle. It stays still if you have turned animations off on your computer.
- On tiles that are two rows tall, sensors, number tiles, 3D printers, lights, blinds and fans have their value in large type.
- From 2x1, a light says how bright it is, a blind how far it is open and a fan how fast it runs.
- Number tiles larger than 1x1 have **-** and **+** buttons you can always see. Before, two arrows appeared only under the mouse.
- Robot vacuums and lawn mowers show their battery on wide tiles, if Home Assistant still reports it with the vacuum or mower itself. Newer versions often have a separate battery sensor, which can be a tile of its own.

### Sensors in five styles

![Sensor tiles in the styles Normal, Gauge, Bar, Perimeter and 24-hour line, in the dark and the light theme](https://raw.githubusercontent.com/lasselian/prism-desktop/2.0/docs/images/2.0/sensor-styles.png)

- New style: **24-hour line** shows how a sensor went since yesterday, with a dot for now. For a meter, such as one in kWh, it shows the use in each hour. It works for sensors that Home Assistant keeps statistics for.
- The icon, value and name are in the same place in every style. The style adds one thing: a dial, a bar, the lit edge of the tile, or the line.
- The unit after a large number is small and grey, and numbers never have more decimals than Home Assistant sent.
- You can choose the icon of a sensor tile.

### New cards

![The cards of an air conditioner, the weather, a 3D printer and a thermostat](https://raw.githubusercontent.com/lasselian/prism-desktop/2.0/docs/images/2.0/cards.png)

- The card that opens from a tile looks like the tile: the icon, the name and what the device is doing at the top, and clear buttons below. Cards are readable in the light theme, and mirrored in Hebrew and Arabic.
- **Thermostat:** **-**, the temperature and **+** are one control that stays in place while you press. Every mode and fan speed is one press away, and you only see the ones your device has. If yours has a lowest and a highest temperature, both are shown and move together.
- **Lights:** the card has a power button and sliders for brightness, warmth and colour, and shows only what your light can do. While you hold a slider, the colour under your mouse is the real one. Open it with the round button on tiles larger than 1x1, or hold the tile.
- **Fans:** a fan that has more than one speed has the same card, with a power button and a slider that stops at the speeds your fan has. Before, Prism only showed the speed.
- **Curtains:** the slider stays open until you close it, so you can adjust it again. Before, it closed as soon as you let go.
- **Weather:** the card opens at once and shows up to seven days, with the chance of rain and the names of the days in your language.
- **3D printer:** the camera has the full height of the card, and the nozzle and bed temperatures are in large type when nothing is printing. **Pause** and **Stop** are there only while there is a print to pause or stop.
- **Numbers:** `number` entities can now be changed, not only `input_number` helpers. A number tile you already have stays a sensor until you choose *Input number* as its type. Click a number tile for a card with a slider and **-** and **+**. The value is sent when you let go of the slider. Before, you had to hold the tile and drag without seeing how far.
- The colour slider in the tile editor looks and moves like the one for lights, and is mirrored in Hebrew and Arabic.

### A card for your speakers

![The card of a speaker while a song plays, and with the moving light when nothing is playing](https://raw.githubusercontent.com/lasselian/prism-desktop/2.0/docs/images/2.0/speaker-card.png)

- Hold a speaker's tile for its album cover, how far the song is, play and skip, the volume and the source. Before, there was only a volume slider.
- Without an album cover, a soft moving light takes its place, also when nothing is playing.
- The card shows only what your speaker can do.

### Four new border effects

![Shooting Star, Silver Thread, Lunar Halo and Fire Opal, around the window and around tiles](https://raw.githubusercontent.com/lasselian/prism-desktop/2.0/docs/images/2.0/border-effects.gif)

- Choose **Shooting Star**, **Silver Thread**, **Lunar Halo** or **Fire Opal** under *Settings > Appearance*. Each one plays once, and all but Fire Opal start where you pressed.

### Sign in with your browser

![The first start: one button, Connect to Home Assistant](https://raw.githubusercontent.com/lasselian/prism-desktop/2.0/docs/images/2.0/connect.png)

- Press **Connect to Home Assistant**, sign in in your browser, and Prism is connected. There is no token to create or copy.
- Prism looks for Home Assistant at `homeassistant.local`. If it isn't there, type the address you use in your browser.
- Prism creates its own token, named *Prism Desktop* with the computer's name and the time. It is stored as before, and you can remove it in your Home Assistant profile under *Security*.
- If you are already connected, nothing changes. You can still enter an address and a token under *Settings*.

### Add a tile by searching

![Searching for "living" while adding a tile](https://raw.githubusercontent.com/lasselian/prism-desktop/2.0/docs/images/2.0/add-tile.png)

- Press **+** and search for the device. Prism picks the right type, name and icon. Change the name or colour if you like, and press **Save**.
- Everything else, such as the type, display style and shortcut, is under **More options**. A 3D printer or *Pin Window* tile has its own button below the list.
- Button entities (`button`) can now be tiles.

### The rest of the app

- Settings, the tile editor, quick search, Assist, menus and notices match the tiles. Blue marks the main button and what is chosen.
- **Esc** goes back one step: out of the alarm code, a card or Settings, and then it closes the window. As with **Cancel**, changes in Settings that you didn't save are dropped.
- **Page Up** and **Page Down** switch pages, an alarm code can be typed on the keyboard, and with **Tab** you can see which button is chosen.
- Prism asks before it removes a tile, and tells you when Home Assistant refuses what you asked for.
- If you turned animations off in Windows, macOS, KDE or GNOME, Prism doesn't show them either.

### Arabic

- Prism is now available in Arabic, laid out from right to left. Thanks to @abdelrahmanwesamgad for the translation.
- All other translations are complete again. Before, up to 79 texts were in English.

### Fixes

- Quick presses on the **-** and **+** of a number tile are no longer dropped. Before, presses less than half a second apart changed the tile but not Home Assistant.
- Dragging a light's slider no longer floods a slow light with commands. Prism waits for its answer, for at most a second, and then sends the latest value.
- You can resize the same tile again right away. Before, its corner could stop working, and pressing it switched the light instead.
- On screens scaled above 100%, a tile stays in its place while you resize it. Before, it was drawn too large until the movement ended.
- A keyboard shortcut or quick search can no longer unlock a door; before, one key press was enough. They still lock it. To unlock, hold the lock's tile on the dashboard.
- An unlocked door shows an open padlock on a red tile. Before, it showed a closed padlock. A lock whose state isn't known shows a question mark.
- Tiles whose device is offline no longer look switched off: they have an outline of their own. All tiles show it while Prism can't reach Home Assistant.
- On GNOME, the window no longer disappears when it gets the focus with Glass UI off and the Blur my Shell extension set to blur app windows.
- *Show dashboard* in the tray menu no longer closes a window that is already open.
- Settings and the tile editor scroll when they don't fit on the screen. On a small laptop, *Open on startup* was out of reach.
- A new tile no longer starts with the shortcut, display style and other settings of the tile you edited last.
- Tiles for `input_button` helpers press the button. Before, they did nothing.
- The card of a thermostat with a lowest and a highest temperature shows and sends both. Before, it showed 20° and sent a single temperature.
- A temperature you set just before closing the thermostat card is no longer lost.
- The forecast shows the right day when Home Assistant sends its times in UTC. Before, every day could be one off.
- A weather tile shows the right wind speed when Home Assistant doesn't report it in km/h.
- Scripts, automations and closed blinds, and rain, pouring rain and snow on Linux, show the right icon.
- A card or slider opened from a tall tile no longer leaves a black hole below it.
- A notice that appears no longer closes the card you have open.
- Leaving Settings with **Cancel** drops the changes you didn't save. Before, they still showed the next time you opened Settings.
- A shortcut recorded in Settings is saved right away, without pressing **Save**.
- The tile editor says "Edit tile" when you edit one, and its switches can be read in the light theme.
- Editing a tile no longer clears the album art and camera pictures on the other tiles.
- A speaker's tile with an album cover no longer keeps the processor busy while the window is open. Before, Prism redrew the window 30 times a second although nothing moved.
- Switching pages and saving a tile are faster, most of all on a large grid. Only tiles that changed are drawn again.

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
