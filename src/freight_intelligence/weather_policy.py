"""Shared, advisory classification of provider forecast condition labels."""

import re

LEVELS = ("low", "moderate", "high", "severe")
RULES = {
    "freezing precipitation": (r"freezing rain|freezing drizzle|ice pellets", "high"),
    "snow": (r"snow|flurr", "moderate"),
    "reduced visibility": (r"fog|blowing snow|blizzard", "moderate"),
    "thunderstorm": (r"thunderstorm", "high"),
    "rain": (r"\brain\b|drizzle|rain showers", "low"),
    "heavy precipitation": (r"heavy (?:rain|snow)|blizzard", "severe"),
    "wind": (r"windy|strong winds", "moderate"),
}
NEUTRAL = {
    "clear", "sunny", "cloudy", "overcast", "mainly sunny", "mainly clear",
    "partly cloudy", "mostly cloudy", "a mix of sun and cloud", "increasing cloudiness",
    "clearing", "decreasing cloudiness",
}


def severity_policy(overrides):
    if not isinstance(overrides, dict):
        raise ValueError("weather_severity must map known hazards to severity levels.")
    for hazard, level in overrides.items():
        if hazard not in RULES or level not in LEVELS:
            raise ValueError(f"Invalid weather_severity rule for {hazard}.")
    return {hazard: overrides.get(hazard, default) for hazard, (_, default) in RULES.items()}


def classify(condition, policy):
    label = condition.casefold().strip()
    hazards = {hazard: policy[hazard] for hazard, (pattern, _) in RULES.items() if re.search(pattern, label)}
    if hazards:
        return max(hazards.values(), key=LEVELS.index), hazards
    return ("no_flags" if label in NEUTRAL else "unknown"), hazards
