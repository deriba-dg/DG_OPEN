"""Colours shared by the app (gui/theme.py) and the result figures (plots.py).

No Qt import here, so figures can be made without the GUI. Change these to
re-skin both at once.
"""
BG = "#f3f4f6"        # window
SURFACE = "#ffffff"   # cards, inputs, plots, figure background
BORDER = "#d9dde3"
INK = "#1c2430"       # text
MUTED = "#6b7480"     # secondary text, axes
GRID = "#e6e9ed"
ACCENT = "#1f4e79"    # primary actions, selection, signal trace, first condition
ACCENT_HOVER = "#27639a"
DANGER = "#a4372f"
OK = "#1e7a4c"
WARN = "#a15c00"

# Conditions, in order: the accent navy, then hues of similar weight that stay
# apart for colour-blind readers (marker and line style repeat the distinction).
CONDITIONS = [ACCENT, "#c9772b", "#3a8f7b", "#8a5a9e", "#6b7480", "#b0483f", "#2f2f2f"]

# Diverging map for "change from baseline": accent navy ← neutral → brick red.
DIVERGING = ["#0f2a44", ACCENT, "#7fa3c4", "#f2f2f2", "#dba197", DANGER, "#5e1a16"]
