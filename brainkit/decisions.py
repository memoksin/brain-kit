"""Recognize narrow decision patterns. Ambiguous prose stays available for human review."""
import re

SETTING = re.compile(r"(.{0,80}\b(?:limit|budget|quota|retention|timeout|default (?:model|provider)|"
                     r"bütçe|sınır|kota|varsayılan model))\s*(?::|=| is )\s*([\w./%+-]+(?: [\w%]+)?)")


def historical(line):
    return line.strip().removeprefix("- ").casefold().startswith(
        ("earlier", "previously", "superseded", "önceki", "eskiden"))


def decision(line):
    text = " ".join(line.strip().removeprefix("- ").casefold().split())
    text = re.sub(r"\s*\(raw/[^()]+\.md\)$", "", text).rstrip(".")
    if historical(text):
        return None
    action = re.fullmatch(r"(always |do not |never )?(enable|disable) (.+)", text)
    if action:
        return ("switch", action[3]), (action[2] == "enable") != (action[1] in ("do not ", "never "))
    status = re.fullmatch(r"(.+?) (?:(?:is|are) )?(enabled|disabled|açık|kapalı|allowed|prohibited|forbidden)", text)
    if status:
        return ("switch", status[1]), status[2] in ("enabled", "açık", "allowed")
    modal = re.match(r"(?:(.{1,100}?) )?\b(must not|should not|do not|never|always|must|should) (.+)$", text)
    if modal:
        positive = modal[2] in ("always", "must", "should")
        verb, _, target = modal[3].partition(" ")
        if verb in ("enable", "disable"):
            return ("switch", modal[1], target), (verb == "enable") == positive
        return ("rule", modal[1], modal[3]), positive
    imperative = re.match(r"(?:use|allow|share|send|push|publish|upload|run|store|save|keep|remove) .+", text)
    if imperative:
        return ("rule", None, text), True
    inline = re.search(r"`([\w.-]+)\s*[=:]\s*([\w.%+-]+)`", text)
    if inline:
        return ("inline", inline[1]), inline[2]
    setting = SETTING.fullmatch(text)
    if setting:
        return ("setting", setting[1]), setting[2]
    return None


def conflicts(lines):
    first = {}
    fence = None
    for n, line in enumerate(lines, 1):
        marker = line.lstrip()[:3]
        if marker in ("```", "~~~"):
            if not fence or fence == marker:
                fence = None if fence else marker
            continue
        if fence or not line.startswith("- "):
            continue
        pair = decision(line)
        if pair:
            key, value = pair
            old, location = first.setdefault(key, (value, n))
            if old != value:
                yield location, n
