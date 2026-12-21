# stardeck-opendeck

Use the **StarDeck** Stream Deck plugin for Star Citizen on **Linux** with
[OpenDeck](https://github.com/nekename/OpenDeck), including its preset profiles
and automatic profile switching.

StarDeck ships Elgato `.streamDeckProfile` presets with several pages (Flight,
Ship, On Foot, Social, Mining, Salvage, Scanning…) and switches between those
pages by itself, following what you are doing in the game. OpenDeck can run the
plugin through Wine, but it has no concept of pages and ignores the Elgato
`switchToProfile` event, so neither the presets nor the page switching work out
of the box. This project fixes both:

- **`sd2opendeck.py`** converts each page of a StarDeck profile into a separate
  OpenDeck profile (`StarDeck Flight`, `StarDeck Ship`, …), with every key's
  settings preserved.
- **`bridge/stardeck-bridge.py`** sits between the plugin and OpenDeck and turns
  the plugin's page changes into OpenDeck profile changes, so the plugin's
  navigation keys and its automatic switching work.
- **`install.sh`** does both and wires the bridge into the plugin.

> Unofficial community project, not affiliated with or endorsed by Cloud Imperium
> Games, Elgato or OpenDeck. No StarDeck files are included: the plugin and its
> profiles come from your own installation.

## Requirements

- Linux with OpenDeck (tested: OpenDeck 2.14.3 on CachyOS) and Wine
- The StarDeck plugin installed **in OpenDeck**
  (`~/.config/opendeck/plugins/com.cloudimperiumgames.stardeck.sdPlugin`)
- Python 3 (standard library only)
- Optional: OpenDeck's Starter Pack plugin, only for `--switch-nav`

Tested with a Stream Deck MK2. Other models (XL, Mini, Plus…) should convert,
but are untested.

## Install

1. Quit OpenDeck completely, including the tray icon. OpenDeck writes its
   profiles back to disk when it exits, which would overwrite the new ones.
2. Run:

   ```bash
   git clone https://github.com/danioki/stardeck-opendeck.git
   cd stardeck-opendeck
   ./install.sh
   ```

   By default this uses the plugin's bundled `StarDeck MK2` profile. You can
   pass another bundled profile name or a file:

   ```bash
   ./install.sh "StarDeck XL"
   ./install.sh ~/Downloads/MyStarDeck.streamDeckProfile
   ```

   With more than one deck connected to OpenDeck, pick it with
   `DEVICE=sd-XXXXXXXX ./install.sh`.
3. Start OpenDeck and select one of the `StarDeck …` profiles.

Profiles that already exist with the same names are backed up to
`~/.config/opendeck/profiles/<device>.bak-<date>/` first. Your other profiles
are not touched.

### Automatic switching in game

The plugin follows the game only when it receives telemetry:

- add `server.game.telemetry.enabled = 1` to `user.cfg` in the game's
  installation folder;
- enter the game's telemetry passphrase (Options > Comms, FOIP, VR & Head
  Tracking) in the plugin's global settings, in OpenDeck's property inspector.

The plugin's own settings decide which page goes with which situation (flight,
crew, on foot, mining, salvage, scanning…). Auto-switching is on by default.

## How it works

```
OpenDeck ──ws──> stardeck-bridge.py ──ws──> sc-streamdeck.exe (Wine)
    ^                 │
    └── 2nd ws: switchProfile "StarDeck Ship"
```

1. `install.sh` adds `"CodePathLin": "bridge/stardeck-bridge.py"` to the plugin's
   `manifest.json` (the original is kept as `manifest.json.orig`), so OpenDeck
   launches the bridge natively instead of the `.exe`.
2. The bridge starts `wine sc-streamdeck.exe` pointed at a local proxy port and
   relays all traffic both ways unchanged.
3. When the plugin sends `switchToProfile` (`"profiles/StarDeck MK2"`, page N),
   the bridge drops it and looks up page N in `pages.json`, which the converter
   writes.
4. OpenDeck only accepts `switchProfile` from the Starter Pack or from the
   internal id `opendeck_alternative_elgato_implementation`. The bridge opens a
   second connection registered under that id and sends the profile change
   there.

The converter keeps each key's `sd_page`/`sd_profile` settings, because the
plugin uses them to know which page is on screen.

## Options

```text
sd2opendeck.py PROFILE OUT_DIR [--device ID] [--prefix "StarDeck "]
               [--cols N --rows N] [--switch-nav]
```

- `--prefix` – name prefix for the generated profiles.
- `--cols/--rows` – override the key grid if the model is not recognised.
- `--switch-nav` – replace StarDeck's navigation keys with Starter Pack
  "Switch Profile" keys. Navigation then works without the bridge, but the
  automatic switching does not.

## Uninstall

```bash
./install.sh --uninstall
```

Run it with OpenDeck closed. It restores the plugin manifest and removes the
bridge. The converted profiles stay; delete them in OpenDeck if you don't want
them.

## Troubleshooting

The bridge logs every page change to
`~/.config/opendeck/plugins/com.cloudimperiumgames.stardeck.sdPlugin/bridge/bridge.log`:

```
switchToProfile 'profiles/StarDeck MK2' page 1 -> switchProfile 'StarDeck Ship' on sd-XXXX
```

- **No `start:` line:** OpenDeck is not launching the bridge. Check that the
  manifest has `CodePathLin` and that the script is executable.
- **`switchToProfile` lines appear but the profile does not change:** OpenDeck
  may have changed which senders it allows (this depends on OpenDeck
  internals), or "Disable Elgato" is on in OpenDeck's settings, which takes the
  id the bridge borrows.
- **No `switchToProfile` lines when playing:** the plugin is not switching
  pages. Check the telemetry setup and the passphrase.
- **It stopped working after updating the plugin:** reinstalling the plugin
  replaces its folder. Run `./install.sh` again.

## License

MIT, see [LICENSE](LICENSE).
