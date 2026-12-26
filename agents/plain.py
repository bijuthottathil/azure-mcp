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


def alarm(item: dict[str, Any]) -> str:
    when = item["event_ts"].replace("T", " ")[:16]
    return (
        f"{when} UTC, {item['severity']}: {item['description']}, {item['value']} {item['unit']} "
        f"({item['alarm_code']}, see {item['procedure_doc_id']})"
    )


def order(item: dict[str, Any]) -> str:
    return f"{item['work_order_id']}, {item['status']}, {item['priority']}: {item['description']}"


def line(item: Any) -> str:
    if not isinstance(item, dict):
        return words(item)
    if {"event_ts", "alarm_code", "procedure_doc_id"} <= item.keys():
        return alarm(item)
    if {"work_order_id", "priority"} <= item.keys():
        return order(item)
    return row(item)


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
    lines += [
        f"- {order['work_order_id']}, {order['status']}: {order['description']}"
        for order in found["work_orders"]
        if order["status"] != "closed"
    ]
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
            lines += [f"**{name.replace('_', ' ').capitalize()}**", *rows(value), ""]
        else:
            lines += [f"{name.replace('_', ' ')}: {words(value)}", ""]
    return "\n".join(lines).strip()
