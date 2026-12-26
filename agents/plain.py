"""Turns what the scripted agents found into readable text, for when no model writes the answer."""

from typing import Any

MOST = 10  # Items shown from one list.
LONG = 600  # Characters shown of one value.


def words(value: Any) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= LONG else text[:LONG].rstrip() + "…"


def row(item: dict[str, Any]) -> str:
    shown = {
        k: v for k, v in item.items() if v is not None and k != "score" and not isinstance(v, dict | list)
    }
    return ", ".join(f"{key.replace('_', ' ')}: {words(value)}" for key, value in shown.items())


def line(item: Any) -> str:
    return row(item) if isinstance(item, dict) else words(item)


def rows(items: list[Any]) -> list[str]:
    lines = [f"- {line(item)}" for item in items[:MOST]]
    if len(items) > MOST:
        lines.append(f"- and {len(items) - MOST} more")
    return lines or ["- none"]


def machine(found: dict[str, Any]) -> list[str]:
    asset, health = found["asset"], found["health"]
    lines = [f"**{asset['asset_id']}**, {asset['name']}: {asset['status']}"]
    if prediction := health["prediction"]:
        lines.append(
            f"- Health score {prediction['health_score']}, about {prediction['remaining_life_days']} days of life left"
        )
    lines += [
        f"- {o['sensor'].replace('_', ' ')} is {o['value']} {o['unit']} (alarm {o['alarm']}, trip {o['trip']})"
        for o in health["over_limit"]
    ] or ["- No sensor is past its limits"]
    return lines


def document(found: dict[str, Any]) -> list[str]:
    section = f", {found['section']}" if found.get("section") else ""
    return [f"**{found['doc_id']}**, {found['title']}{section}", f"- {words(found['content'])}"]


def readable(found: Any) -> str:
    if not isinstance(found, dict):
        return words(found)
    lines: list[str] = []
    for name, value in found.items():
        if name == "assets":
            for one in value:
                lines += [*machine(one), ""]
            if not value:
                lines += ["No machine matches.", ""]
        elif name == "documents":
            for one in value:
                lines += [*document(one), ""]
            if not value:
                lines += ["No document matches.", ""]
        elif name == "source":
            if value == "local stand-in":
                lines += ["These are sample documents.", ""]
        elif isinstance(value, list):
            lines += [f"**{(name[:1].upper() + name[1:]).replace('_', ' ')}**", *rows(value), ""]
        else:
            lines += [f"{name.replace('_', ' ')}: {words(value)}", ""]
    return "\n".join(lines).strip()
