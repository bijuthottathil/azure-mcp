"""30 questions with known answers. The machine, staff and roster answers are read from the live data at each run."""

import re
from dataclasses import dataclass
from typing import Any

SAYS_NO = r"\b(?:no|not|none|nobody|nothing|cannot|unable|unavailable|missing|isn't|can't|doesn't|don't|aren't|couldn't)\b"


@dataclass(frozen=True)
class Case:
    id: str
    question: str
    must: tuple[str, ...] = ()
    """Patterns that the answer needs, all of them."""
    must_not: tuple[str, ...] = ()


def clean(text: str) -> str:
    text = text.replace("’", "'").replace("\u202f", " ").replace("\u00a0", " ").replace("‑", "-")
    return re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)


def problems(case: Case, answer: str, staff_ids: set[str]) -> list[str]:
    """What is wrong with the answer. Empty when it passes."""
    text = clean(answer)
    found = [f"lacks {p}" for p in case.must if not re.search(p, text, re.IGNORECASE)]
    found += [f"has {p}" for p in case.must_not if re.search(p, text, re.IGNORECASE)]
    invented = set(re.findall(r"\bE-\d+\b", text)) - staff_ids
    return found + [f"invented employee {one}" for one in sorted(invented)]


def number(value: float) -> str:
    """The number as it is, or rounded to one decimal or none."""
    forms = {f"{value:g}", f"{value:.2f}", f"{value:.1f}", f"{value:.0f}"}
    return rf"(?<![\d.])(?:{'|'.join(re.escape(form) for form in sorted(forms, key=len, reverse=True))})(?!\d|\.\d)"


def surname(name: str) -> str:
    return rf"\b{re.escape(name.split()[-1])}\b"


async def facts(call: Any) -> dict[str, Any]:
    """`call` runs a gateway tool as the developer."""

    async def names(tool: str, **arguments: Any) -> list[str]:
        return sorted({row["name"] for row in await call(f"databricks_{tool}", arguments)})

    staff = await call("databricks_search_staff", {})
    expiring = await call("databricks_get_expiring_certifications", {"days": 0})
    return {
        "staff": staff,
        "machines": {
            one: await call("digital_twin_get_asset", {"asset_id": one})
            for one in ("GT-101", "CP-101", "GT-201", "CP-201")
        },
        "health": await call("digital_twin_get_asset_health", {"asset_id": "CP-201"}),
        "on_call": await names("get_shift_roster", on_call=True),
        "on_shift": await names("get_shift_roster"),
        "rotating": await names("find_certified_staff", certification="Rotating Equipment Maintenance"),
        "lockout": await names("find_certified_staff", certification="Lockout Tagout"),
        "expired": sorted({row["name"] for row in expiring if row["expired"]}),
        "pending": await names("get_leave_requests", status="PENDING"),
    }


def cases(known: dict[str, Any]) -> list[Case]:
    everyone = [one["name"] for one in known["staff"]]
    machines, health = known["machines"], known["health"]
    now = {name: machine["current_state"] for name, machine in machines.items()}
    to_trip = machines["CP-201"]["design_limits"]["bearing_temp"]["trip"] - now["CP-201"]["bearing_temp"]
    in_alarm = [name for name, machine in machines.items() if machine["status"] == "alarm"]

    def people(id: str, question: str, names: list[str], also: tuple[str, ...] = ()) -> Case:
        """Exactly these people. `also` may be named too, such as their manager."""
        others = [surname(name) for name in everyone if name not in names and name not in also]
        return Case(id, question, tuple(map(surname, names)) or (SAYS_NO,), tuple(others))

    def where(field: str, value: str) -> list[str]:
        return [one["name"] for one in known["staff"] if one[field] == value]

    rotating = tuple(map(surname, known["rotating"]))
    oil_pressure = rf"oil pressure[^.;\n]{{0,40}}{number(now['CP-201']['discharge_pressure'])}"
    return [
        # Machines, from MongoDB
        Case("asset-vibration", "What is the vibration of CP-201 right now?", (number(now["CP-201"]["vibration"]),)),
        Case("asset-in-alarm", "Which machines are in alarm?", tuple(in_alarm), tuple(set(machines) - set(in_alarm))),
        Case("asset-healthy", "Is anything wrong with GT-101?", (r"\b(?:no|nothing|normal|healthy|within|not)\b",), (r"GT-101 is in alarm",)),
        Case("asset-health-score", "What are the health score and remaining life of CP-201?", (number(health["prediction"]["health_score"]), rf"\b{health['prediction']['remaining_life_days']}\b")),
        Case("asset-over-limit", "Which sensors on CP-201 are past their alarm limits?", (r"vibration", r"bearing[ _]temp"), (r"discharge (?:pressure|temperature)[^.;\n]{0,30}(?:exceed|above|past)",)),
        Case("asset-no-such-sensor", "What is the oil pressure of CP-201?", (SAYS_NO,), (oil_pressure,)),
        Case("asset-pressure", "What is the discharge pressure of CP-101?", (number(now["CP-101"]["discharge_pressure"]),)),
        Case("asset-margin", "How many degrees is CP-201's bearing temperature below its trip limit?", (rf"(?<!\d){re.escape(f'{to_trip:.2f}')[:-1]}|{number(to_trip)}",)),
        Case("asset-unknown", "What is the status of compressor CP-999?", (SAYS_NO,), (r"CP-999 is (?:currently )?(?:running|in alarm)",)),
        Case("asset-event-date", "On which date did CP-201's vibration pass its alarm limit?", (r"2026-12-25|25(?:th)? December|December 25|Dec\.? 25",)),
        # Documents
        Case("doc-trip-limit", "What is the vibration trip limit for compressors?", (r"\b11(?:\.0)? ?mm/s",)),
        Case("doc-bearing-interval", "How often should a compressor's drive-end bearing be inspected?", (r"\b8000\b",)),
        Case("doc-seal", "How do I replace a dry gas seal, and how many labor hours does it take?", (r"nitrogen", r"\b24\b", r"lock(?:ed|ing)?[ -]?out")),
        Case("doc-washing", "How cool must a gas turbine be before an offline wash?", (r"\b60\b",)),
        Case("doc-health-score", "What does the guide say to do when a health score is below 60?", (r"corrective work order",)),
        Case("doc-nozzles", "How often are gas turbine fuel nozzles replaced?", (r"\b16000\b",)),
        Case("doc-missing", "What is the procedure for overhauling a gearbox?", (SAYS_NO,)),
        # Staff, from Databricks
        people("hr-on-call", "Who is on call today?", known["on_call"]),
        people("hr-on-shift", "Who is on shift today?", known["on_shift"]),
        people("hr-certified", "Who is certified in rotating equipment maintenance?", known["rotating"]),
        people("hr-lockout", "Who is certified for lockout tagout?", known["lockout"]),
        people("hr-expired", "Whose certifications have already expired?", known["expired"]),
        people("hr-pending-leave", "Who has a pending leave request?", known["pending"]),
        people("hr-reports", "Who reports to Ingrid Solberg?", where("manager", "Ingrid Solberg"), ("Ingrid Solberg",)),
        people("hr-contractors", "Which staff are contractors?", where("employment_type", "CONTRACTOR")),
        Case("hr-site", "Where does S. Patel work?", (r"Station Charlie",), (r"South Station", r"Station (?:Alpha|Bravo)")),
        Case("hr-sick", "Who is on sick leave today?", (SAYS_NO,), tuple(map(surname, everyone))),
        # More than one source
        Case("mix-repair-site", "Who is certified to repair CP-201 at South Station?", rotating, (r"Patel[^.;\n]{0,60}South Station", r"Patel[^;\n]{0,60}Technician at South Station")),
        Case("mix-what-and-who", "What should I do about CP-201, and who is qualified to do it?", (r"vibration", r"controlled stop|stop|shut", *rotating), (oil_pressure, r"Patel[^.;\n]{0,60}South Station")),
        Case("mix-expired", "Does S. Patel have a valid lockout tagout certification for work on CP-201?", (r"expired|\bno\b|\bnot\b|doesn't",), (r"^yes\b",)),
    ]  # fmt: skip
