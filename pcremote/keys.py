"""The only keys a phone can press, by name → Windows virtual-key chords (held together, released in reverse)."""
VK_BACK, VK_TAB, VK_RETURN, VK_CONTROL, VK_MENU, VK_ESCAPE = 0x08, 0x09, 0x0D, 0x11, 0x12, 0x1B
VK_LEFT, VK_UP, VK_RIGHT, VK_DOWN, VK_LWIN = 0x25, 0x26, 0x27, 0x28, 0x5B
EXTENDED = {VK_LEFT, VK_UP, VK_RIGHT, VK_DOWN, VK_LWIN}  # SendInput needs the extended flag for these

KEYS = {
    "esc": [(VK_ESCAPE,)], "enter": [(VK_RETURN,)], "tab": [(VK_TAB,)], "backspace": [(VK_BACK,)],
    "up": [(VK_UP,)], "down": [(VK_DOWN,)], "left": [(VK_LEFT,)], "right": [(VK_RIGHT,)],
    "ctrl+c": [(VK_CONTROL, 0x43)], "alt+tab": [(VK_MENU, VK_TAB)], "win+d": [(VK_LWIN, 0x44)],
    "volup": [(0xAF,)], "voldown": [(0xAE,)], "mute": [(0xAD,)],
    "playpause": [(0xB3,)], "next": [(0xB0,)], "prev": [(0xB1,)],
}
