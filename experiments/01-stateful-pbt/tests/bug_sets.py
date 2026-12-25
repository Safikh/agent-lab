import os

from stateful_pbt import models

_PRESETS: dict[str, tuple[str, ...]] = {
    "clean": (),
    "bugs1_5": ("bug_1", "bug_2", "bug_3", "bug_4", "bug_5"),
    "bugs2_5": ("bug_2", "bug_3", "bug_4", "bug_5"),
}


def bug_config_from_name(name: str | None) -> models.BugConfig:
    raw = (name or "clean").strip().lower()
    tokens = _PRESETS[raw] if raw in _PRESETS else tuple(t.strip() for t in raw.split(",") if t.strip())
    if any(t not in {"bug_1", "bug_2", "bug_3", "bug_4", "bug_5"} for t in tokens):
        raise ValueError(f"Unknown AGENT_BUG_SET token in {raw!r}; expected clean|bugs1_5|bug_1..bug_5")
    return models.BugConfig(**{t: True for t in tokens})


def active_bug_config() -> models.BugConfig:
    return bug_config_from_name(os.environ.get("AGENT_BUG_SET", "clean"))
