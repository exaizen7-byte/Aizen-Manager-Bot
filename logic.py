import re

UNITS = {"m": 60, "h": 3600, "d": 86400, "w": 604800}

def parse_duration(text: str) -> int:
    m = re.fullmatch(r"([0-9]{1,6})([mhdw])", text.lower())
    seconds = int(m[1]) * UNITS[m[2]] if m else 0
    # Telegram treats very short or >366 day restrictions as permanent
    if not 60 <= seconds <= 365 * 86400:
        raise ValueError("Duration must be 1m to 365d, e.g. 30m, 2h, 1d, 1w.")
    return seconds

def parse_args(args: str | None, has_reply: bool, timed: bool):
    """Return (target or None when replying, seconds or None, reason)."""
    words = (args or "").split()
    target = None
    if has_reply:
        if words and re.fullmatch(r"@\w+|[0-9]{6,}", words[0]):
            raise ValueError("Use a reply or a user ID/@username, not both.")
    else:
        if not words:
            raise ValueError("Reply to a user, or give an ID or @username.")
        target = words.pop(0)
    seconds = None
    if timed:
        if not words:
            raise ValueError("Give a duration, e.g. 30m.")
        seconds = parse_duration(words.pop(0))
    return target, seconds, " ".join(words)[:500]

def escalation(warns: int, limit: int, strikes: int) -> str | None:
    if warns < limit:
        return None
    return "mute" if strikes == 0 else "ban"
