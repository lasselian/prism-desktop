from types import SimpleNamespace as Key

import pytest

from core.shortcuts import Shortcut, format_combo, key_matches, modifier_name, parse_shortcut


@pytest.mark.parametrize(
    "text, mods, key, vk",
    [
        ("<ctrl>+<alt>+h", {"ctrl", "alt"}, "h", None),
        (" <shift> + <f1> ", {"shift"}, "<f1>", None),
        ("<ctrl>+<102>", {"ctrl"}, "<102>", 102),
        ("<ctrl>+", {"ctrl"}, None, None),
        ("x", set(), "x", None),
    ],
)
def test_parse_shortcut(text, mods, key, vk):
    shortcut = parse_shortcut(text)
    assert shortcut == Shortcut(frozenset(mods), key)
    assert shortcut.vk == vk


@pytest.mark.parametrize(
    "name, expected",
    [
        ("ctrl_l", "ctrl"),
        ("alt_gr", "alt"),
        ("shift_r", "shift"),
        ("cmd", "cmd"),
        ("win", "cmd"),
        ("f1", None),
        (None, None),
    ],
)
def test_modifier_name(name, expected):
    assert modifier_name(Key(name=name)) == expected


def test_format_combo_orders_modifiers_and_ignores_modifier_only():
    keys = [Key(name="shift"), Key(name="ctrl_l"), Key(char="h", vk=72)]
    assert format_combo(keys) == "<ctrl>+<shift>+h"
    assert format_combo([Key(name="ctrl_l")]) is None


def test_key_matches_vk_char_and_named_keys():
    assert key_matches(Key(vk=102), "<102>")
    assert key_matches(Key(char="H", vk=None), "h")
    assert key_matches(Key(char="\x08", vk=72), "h")  # char suppressed by Ctrl
    assert not key_matches(Key(char=None, vk=102), "f")  # numpad VK is not chr(vk)
    assert key_matches(Key(name="f5"), "<f5>")
