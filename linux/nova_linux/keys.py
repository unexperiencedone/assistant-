"""Key sequences as keyvals, for the extension's virtual keyboard.

Automations and agents already write keys in pywinauto's syntax ("^l", "{ENTER}",
"{VK_LWIN down}{DOWN}{VK_LWIN up}"), so Linux reads the same syntax rather than
inventing a second one:

    ^ Ctrl   % Alt   + Shift   # Super     ~ Enter
    {ENTER} {TAB} {ESC} {F5} {DOWN 3}  named keys, optionally repeated
    {VK_LWIN down} ... {VK_LWIN up}    hold and release
    ^(ac)                              a modifier over a group
    {{} {}} {^} {%} {+} {~}            the characters themselves

Keyvals are the X11/GDK ones, fixed for decades, so the table is plain numbers and needs
no display or toolkit to build.
"""

from __future__ import annotations

import re

NAMED = {
    "ENTER": 0xFF0D, "RETURN": 0xFF0D, "VK_RETURN": 0xFF0D, "TAB": 0xFF09, "VK_TAB": 0xFF09,
    "ESC": 0xFF1B, "ESCAPE": 0xFF1B, "VK_ESCAPE": 0xFF1B,
    "BACKSPACE": 0xFF08, "BKSP": 0xFF08, "BS": 0xFF08, "VK_BACK": 0xFF08,
    "DELETE": 0xFFFF, "DEL": 0xFFFF, "VK_DELETE": 0xFFFF, "INSERT": 0xFF63, "INS": 0xFF63,
    "HOME": 0xFF50, "END": 0xFF57, "PGUP": 0xFF55, "PAGEUP": 0xFF55, "PGDN": 0xFF56, "PAGEDOWN": 0xFF56,
    "LEFT": 0xFF51, "UP": 0xFF52, "RIGHT": 0xFF53, "DOWN": 0xFF54,
    "VK_LEFT": 0xFF51, "VK_UP": 0xFF52, "VK_RIGHT": 0xFF53, "VK_DOWN": 0xFF54,
    "SPACE": 0x20, "VK_SPACE": 0x20, "APPS": 0xFF67, "MENU": 0xFF67, "PRTSC": 0xFF61, "PRINT": 0xFF61,
    "CAPSLOCK": 0xFFE5,
    "VK_LWIN": 0xFFEB, "LWIN": 0xFFEB, "WIN": 0xFFEB, "SUPER": 0xFFEB, "VK_RWIN": 0xFFEC,
    "VK_CONTROL": 0xFFE3, "VK_LCONTROL": 0xFFE3, "CTRL": 0xFFE3, "VK_RCONTROL": 0xFFE4,
    "VK_MENU": 0xFFE9, "VK_LMENU": 0xFFE9, "ALT": 0xFFE9, "VK_RMENU": 0xFFEA,
    "VK_SHIFT": 0xFFE1, "VK_LSHIFT": 0xFFE1, "SHIFT": 0xFFE1, "VK_RSHIFT": 0xFFE2,
    "VK_MEDIA_PLAY_PAUSE": 0x1008FF14, "VK_MEDIA_NEXT_TRACK": 0x1008FF17, "VK_MEDIA_PREV_TRACK": 0x1008FF16,
    "VK_MEDIA_STOP": 0x1008FF15, "VK_VOLUME_UP": 0x1008FF13, "VK_VOLUME_DOWN": 0x1008FF11,
    "VK_VOLUME_MUTE": 0x1008FF12,
}
for _n in range(1, 25):
    NAMED[f"F{_n}"] = NAMED[f"VK_F{_n}"] = 0xFFBE + _n - 1

MODIFIERS = {"^": NAMED["CTRL"], "%": NAMED["ALT"], "+": NAMED["SHIFT"], "#": NAMED["SUPER"]}

# Windows virtual-key codes the automations pass to press_vk, for the ones with a Linux
# keyval (media and volume keys; the rest are named above).
VK_CODES = {0xB3: NAMED["VK_MEDIA_PLAY_PAUSE"], 0xB0: NAMED["VK_MEDIA_NEXT_TRACK"],
            0xB1: NAMED["VK_MEDIA_PREV_TRACK"], 0xB2: NAMED["VK_MEDIA_STOP"],
            0xAF: NAMED["VK_VOLUME_UP"], 0xAE: NAMED["VK_VOLUME_DOWN"], 0xAD: NAMED["VK_VOLUME_MUTE"]}


class KeySyntaxError(ValueError):
    pass


def keyval(char: str) -> int:
    """The keyval for one character: Latin-1 maps to itself, anything else is Unicode."""
    if char == "\n":
        return NAMED["ENTER"]
    if char == "\t":
        return NAMED["TAB"]
    code = ord(char)
    return code if 0x20 <= code <= 0xFF else 0x01000000 + code


def tap(value: int) -> list[tuple[int, bool]]:
    return [(value, True), (value, False)]


def text_events(text: str) -> list[tuple[int, bool]]:
    """Typing `text` literally, one character at a time."""
    events: list[tuple[int, bool]] = []
    for char in text:
        events += tap(keyval(char))
    return events


_BRACE = re.compile(r"\{([^{}]+|\{|\})\}")


def parse(spec: str) -> list[tuple[int, bool]]:
    """pywinauto-style keys -> [(keyval, pressed), ...]."""
    events: list[tuple[int, bool]] = []
    held: list[int] = []      # modifiers waiting for the next key or group
    i = 0

    def press(value: int) -> None:
        nonlocal held
        mods, held = held, []
        events.extend((m, True) for m in mods)
        events.extend(tap(value))
        events.extend((m, False) for m in reversed(mods))

    while i < len(spec):
        char = spec[i]
        if char in MODIFIERS:
            held.append(MODIFIERS[char])
            i += 1
            continue
        if char == "(":
            end = spec.find(")", i)
            if end < 0:
                raise KeySyntaxError(f"unclosed ( in {spec!r}")
            mods, held = held, []
            events.extend((m, True) for m in mods)
            events.extend(parse(spec[i + 1:end]))
            events.extend((m, False) for m in reversed(mods))
            i = end + 1
            continue
        if char == "~":
            press(NAMED["ENTER"])
            i += 1
            continue
        if char == "{":
            match = _BRACE.match(spec, i)
            if not match:
                raise KeySyntaxError(f"unclosed {{ in {spec!r}")
            body = match.group(1)
            i = match.end()
            if body in ("{", "}", "^", "%", "+", "~", "(", ")", "#"):
                press(keyval(body))
                continue
            parts = body.split()
            name = parts[0].upper()
            value = NAMED.get(name)
            if value is None and len(parts[0]) == 1:
                value = keyval(parts[0])
            if value is None:
                raise KeySyntaxError(f"unknown key {{{body}}}")
            action = parts[1].lower() if len(parts) > 1 else ""
            if action == "down":
                events.append((value, True))
            elif action == "up":
                events.append((value, False))
            else:
                count = int(action) if action.isdigit() else 1
                for _ in range(max(1, count)):
                    press(value)
            continue
        press(keyval(char))
        i += 1
    return events
