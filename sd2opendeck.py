#!/usr/bin/env python3
"""Convert a StarDeck .streamDeckProfile (Elgato format) into OpenDeck profiles.

Each page of the Elgato profile becomes one OpenDeck profile named
"<prefix><page name>" (e.g. "StarDeck Flight"). A pages.json file mapping
page index -> OpenDeck profile is written too, for stardeck-bridge.py.

Usage:
  sd2opendeck.py PROFILE.streamDeckProfile OUT_DIR [--device sd-XXXX]
                 [--prefix "StarDeck "] [--cols N --rows N] [--switch-nav]

Requires the StarDeck plugin (and, for --switch-nav, the Starter Pack) to be
installed in OpenDeck: action definitions are read from their manifests.
"""
import argparse, glob, json, os, sys, zipfile

OD = os.path.expanduser("~/.config/opendeck")
STARDECK = "com.cloudimperiumgames.stardeck.sdPlugin"
STARTERPACK = "com.amansprojects.starterpack.sdPlugin"

# Elgato model code -> (columns, rows). Only the MK2 has been tested.
GRIDS = {
    "20GAA9901": (5, 3), "20GAA9902": (5, 3), "20GBA9901": (5, 3),  # original / MK2
    "20GAT9901": (8, 4), "20GAT9902": (8, 4),                        # XL
    "20GAI9901": (3, 2), "20GAI9902": (3, 2),                        # Mini
    "20GBD9901": (4, 2),                                             # Plus
}


def state_obj(plugin_dir, st):
    img = st.get("Image")
    return {
        "alignment": {"top": "top", "bottom": "bottom"}.get(st.get("TitleAlignment"), "middle"),
        "background_colour": "#000000",
        "colour": st.get("TitleColor", "#FFFFFF"),
        "family": "Liberation Sans",
        "image": f"plugins/{plugin_dir}/{img}.png" if img else "",
        "image_override": None,
        "image_scale": 100,
        "name": st.get("Name", ""),
        "show": st.get("ShowTitle", True),
        "size": int(st.get("FontSize", 16)),
        "stroke_colour": "#000000",
        "stroke_size": 3,
        "style": "Regular",
        "text": st.get("Title", ""),
        "text_override": None,
        "underline": False,
    }


def load_actions(plugin_dir):
    """Build OpenDeck action objects from an installed plugin's manifest."""
    path = os.path.join(OD, "plugins", plugin_dir, "manifest.json")
    try:
        m = json.load(open(path))
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError:
        sys.exit(f"{path} is not readable JSON; install the plugin through OpenDeck first.")
    out = {}
    for a in m["Actions"]:
        pi = a.get("PropertyInspectorPath") or m.get("PropertyInspectorPath")
        out[a["UUID"]] = {
            "controllers": a.get("Controllers", ["Keypad"]),
            "disable_automatic_states": bool(a.get("DisableAutomaticStates", False)),
            "encoder": None,
            "icon": f"plugins/{plugin_dir}/{a['Icon']}@2x.png",
            "name": a["Name"],
            "plugin": plugin_dir,
            "property_inspector": f"plugins/{plugin_dir}/{pi}" if pi else "",
            "states": [state_obj(plugin_dir, s) for s in a.get("States", [{}])],
            "supported_in_multi_actions": a.get("SupportedInMultiActions", True),
            "tooltip": a.get("Tooltip", ""),
            "uuid": a["UUID"],
            "visible_in_action_list": a.get("VisibleInActionsList", True),
        }
    return out


def detect_device():
    devs = sorted(os.path.basename(p) for p in glob.glob(os.path.join(OD, "profiles", "*"))
                  if os.path.isdir(p))
    if len(devs) == 1:
        return devs[0]
    sys.exit(f"Could not pick a device automatically (found: {devs or 'none'}); pass --device.")


def switch_key(actions, idx, device, target, label):
    act = actions[f"com.amansprojects.starterpack.switchprofile"]
    st = dict(act["states"][0])
    st.update(alignment="bottom", size=11, style="Bold", stroke_size=0, text_override=label)
    return {
        "action": act, "children": None, "context": f"Keypad.{idx}.0", "current_state": 0,
        "settings": {"anticlockwise": "Default", "clockwise": "Default",
                     "device": device, "profile": target},
        "states": [st],
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("profile", help="StarDeck .streamDeckProfile file")
    ap.add_argument("out", help="output directory")
    ap.add_argument("--device", help="OpenDeck device id (default: the only one in ~/.config/opendeck/profiles)")
    ap.add_argument("--prefix", default="StarDeck ", help="name prefix for the OpenDeck profiles")
    ap.add_argument("--cols", type=int); ap.add_argument("--rows", type=int)
    ap.add_argument("--switch-nav", action="store_true",
                    help="replace StarDeck page-nav keys with Starter Pack 'Switch Profile' (works without the bridge)")
    a = ap.parse_args()

    actions = load_actions(STARDECK)
    if not actions:
        sys.exit(f"StarDeck plugin not found in {OD}/plugins; install it in OpenDeck first.")
    actions.update(load_actions(STARTERPACK))

    z = zipfile.ZipFile(a.profile)
    top = next(json.loads(z.read(n)) for n in z.namelist() if n.count("/") == 1 and n.endswith("manifest.json"))
    model = top.get("Device", {}).get("Model", "")
    cols, rows = GRIDS.get(model, (None, None))
    cols, rows = a.cols or cols, a.rows or rows

    pages = {}  # sd_page -> (name, actions)
    for n in z.namelist():
        if "/Profiles/" not in n or not n.endswith("manifest.json"):
            continue
        p = json.loads(z.read(n))
        acts = (p.get("Controllers") or [{}])[0].get("Actions") or {}
        if not acts:
            continue
        sd_page = next((v["Settings"]["sd_page"] for v in acts.values() if "sd_page" in v.get("Settings", {})), None)
        pages[sd_page] = (p.get("Name") or f"Page {sd_page}", acts)
    if not pages:
        sys.exit("No pages with actions found in this profile.")

    if not (cols and rows):  # unknown model: infer from the furthest key used
        pos = [tuple(map(int, k.split(","))) for _, acts in pages.values() for k in acts]
        cols, rows = max(c for c, _ in pos) + 1, max(r for _, r in pos) + 1
        print(f"Unknown model {model!r}: guessed a {cols}x{rows} grid (override with --cols/--rows)")

    device = a.device or (detect_device() if a.switch_nav else None)
    names = {k: a.prefix + v[0] for k, v in pages.items()}
    os.makedirs(a.out, exist_ok=True)
    for sd_page, (_, acts) in sorted(pages.items(), key=lambda x: (x[0] is None, x[0])):
        keys = [None] * (cols * rows)
        for pos, v in acts.items():
            c, r = map(int, pos.split(","))
            idx = r * cols + c
            s = dict(v.get("Settings", {}))
            if a.switch_nav and v["UUID"].endswith(".page-nav"):
                target = names.get(s.get("nav_page", 1) - 1)
                keys[idx] = switch_key(actions, idx, device, target, s.get("nav_label", ""))
                continue
            act = actions.get(v["UUID"])
            if not act:
                print(f"  {names[sd_page]}: skipped key {idx}, unknown action {v['UUID']}")
                continue
            keys[idx] = {"action": act, "children": None, "context": f"Keypad.{idx}.0",
                         "current_state": 0, "settings": s,
                         "states": [dict(x) for x in act["states"]]}
        with open(os.path.join(a.out, names[sd_page] + ".json"), "w") as f:
            json.dump({"infobars": [], "keys": keys, "sliders": []}, f, indent=2)
        print(f"wrote '{names[sd_page]}' ({sum(k is not None for k in keys)} keys)")

    # page index -> OpenDeck profile, for stardeck-bridge.py
    prof = next((v["Settings"]["sd_profile"] for _, acts in pages.values() for v in acts.values()
                 if "sd_profile" in v.get("Settings", {})), top.get("Name"))
    n = max(k for k in pages if k is not None) + 1
    with open(os.path.join(a.out, "pages.json"), "w") as f:
        json.dump({prof: [names.get(i) for i in range(n)]}, f, indent=2)
    print(f"wrote pages.json for '{prof}'")


if __name__ == "__main__":
    main()
