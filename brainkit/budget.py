"""Nightly spend budget in provider-neutral units, scaled by the learned size of the plan's window."""
import json
import statistics

from .common import conf, write_atomic

# 2026-12-14: about 1.14M units used about 30% of a Claude Pro 5h window.
DEFAULT_UNITS_PER_PCT = 40_000
SAMPLES = 10
MIN_DELTA_PCT = 2  # Limits report whole percents; a smaller delta is mostly rounding.
WEEK = 7 * 86400


# Plan limits follow the model's price tier: Haiku/Luna ~1/3 of Sonnet/Sol, Opus/Astra ~5/3.
TIERS = (("haiku", 1 / 3), ("luna", 1 / 3), ("opus", 5 / 3), ("astra", 5 / 3))


def units(usage, model=None):
    """Sonnet-equivalent weighted tokens: output costs about 5x input; cache reads about a tenth."""
    usage = usage if isinstance(usage, dict) else {}
    raw = ((usage.get("input_tokens") or 0) + (usage.get("cache_creation_input_tokens") or 0)
           + 5 * (usage.get("output_tokens") or 0) + (usage.get("cache_read_input_tokens") or 0) // 10)
    weight = next((w for name, w in TIERS if name in str(model or "").lower()), 1)
    return round(raw * weight)


def spent(state, since):
    total = 0
    try:
        with (state / "spend.jsonl").open(encoding="utf-8") as rows:
            for line in rows:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and (row.get("t") or 0) >= since:
                    total += row.get("units") or 0
    except FileNotFoundError:
        pass
    return total


def _samples(state):
    try:
        data = json.loads((state / "calibration.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def units_per_pct(state, provider):
    learned = [s for s in _samples(state).get(provider) or [] if isinstance(s, (int, float)) and s > 0]
    if learned:
        return int(statistics.median(learned))
    return conf(state.parent).get("nightly_units_per_pct", DEFAULT_UNITS_PER_PCT)


def learn(state, provider, spent_units, delta_pct):
    """Record how many units one percent of the window cost; the run's own spend is the probe."""
    if delta_pct < MIN_DELTA_PCT or spent_units <= 0:
        return
    data = _samples(state)
    data[provider] = [*(data.get(provider) or []), int(spent_units / delta_pct)][-SAMPLES:]
    write_atomic(state / "calibration.json", json.dumps(data, indent=2) + "\n")


def caps(base, state, provider):
    """(per-window cap, per-week cap) in units."""
    settings = conf(base)
    per_pct = units_per_pct(state, provider)
    window = settings.get("nightly_window_pct", 3) * per_pct
    week = settings.get("nightly_week_pct", 20) * settings.get("nightly_week_windows", 4.5) * per_pct
    return int(window), int(week)


def week_left(base, state, provider, stamp):
    return max(0, caps(base, state, provider)[1] - spent(state, stamp - WEEK))
