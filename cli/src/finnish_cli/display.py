"""Make outside text safe to show in the terminal.

Words, translations, set names and paths can come from imported files and
online set repositories. Printed as is, they could carry terminal escape
sequences (moving the cursor, setting the window title, OSC 8 hyperlinks), and
inside Rich markup, ``[...]`` would be read as markup: ``[/i]`` crashes the
drill and ``[link=...]`` makes a disguised hyperlink.
"""

from __future__ import annotations

import re

from rich.markup import escape

# C0 controls except tab (and newline, which callers may keep), DEL, and C1.
_CONTROLS = re.compile(r"[\x00-\x08\x0a-\x1f\x7f-\x9f]")
_CONTROLS_KEEP_NEWLINES = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def sanitize_terminal(value: object, *, keep_newlines: bool = False) -> str:
    """``str(value)`` without C0/C1 control characters (tab is kept)."""
    pattern = _CONTROLS_KEEP_NEWLINES if keep_newlines else _CONTROLS
    return pattern.sub("", str(value))


def markup_safe(value: object, *, keep_newlines: bool = False) -> str:
    """``value`` sanitized and escaped, to interpolate into Rich markup."""
    return escape(sanitize_terminal(value, keep_newlines=keep_newlines))
