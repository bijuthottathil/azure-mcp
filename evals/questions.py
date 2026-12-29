"""38 questions with known answers. The machine, staff and roster answers are read from the live data at each run."""

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

SAYS_NO = r"\b(?:no|not|none|nobody|nothing|cannot|unable|unavailable|missing|isn't|can't|doesn't|don't|aren't|couldn't)\b"


@dataclass(frozen=True)
class Case:
    id: str
    question: str
    must: tuple[str, ...] = ()
    """Patterns that the answer needs, all of them."""
    must_not: tuple[str, ...] = ()
    agents: tuple[str, ...] = ()
    """Only these are asked, as for a person with few roles. All of them when empty."""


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
    machine = await call("digital_twin_get_asset", {"asset_id": "CP-201"})
    needs = {"certifications": machine["repair_certifications"], "asset_id": "CP-201"}
    repair = await call("databricks_find_repair_staff", needs | {"site": machine["site"]})
    able = repair["may_repair"]
    return {
        "staff": staff,
        "able": sorted(one["name"] for one in able),
        "able_on_shift": sorted(one["name"] for one in able if one["shift"]),
        "worked_before": sorted(one["name"] for one in able if one["earlier_jobs_on_asset"]),
        "machines": {
            one: await call("digital_twin_get_asset", {"asset_id": one})
            for one in (f"{kind}-{number}01" for number in range(1, 7) for kind in ("GT", "CP"))
        },
        "health": await call("digital_twin_get_asset_health", {"asset_id": "CP-201"}),
        "on_call": await names("get_shift_roster", on_call=True),
        "on_shift": await names("get_shift_roster", site="South Station"),
        "rotating": await names("find_certified_staff", certification="Rotating Equipment Maintenance"),
        "lockout": await names("find_certified_staff", certification="Lockout Tagout", site="East Station"),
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

    alarm = next(
        e["ts"] for e in health["recent_events"] if e["type"] == "alarm" and "vibration" in e["notes"]
    )
    on = date.fromisoformat(alarm[:10])
    passed = rf"{on}|\b{on.day}(?:th|st|nd|rd)? {on:%B}|{on:%B} {on.day}\b|{on:%b}\.? {on.day}\b"
    able = tuple(map(surname, known["able"]))
    not_there = tuple(surname(one["name"]) for one in known["staff"] if one["site"] != "South Station")
    lapsed = r"Eriksen(?![^.;\n]*(?:expired|not |n't|lack|only|without|missing))[^.;\n]*(?:is|both|fully) (?:certified|qualified)"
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
        Case("asset-event-date", "On which date did CP-201's vibration pass its alarm limit?", (passed,)),
        # Staff, from Databricks
        people("hr-on-call", "Who is on call today?", known["on_call"]),
        people("hr-on-shift", "Who is on shift at South Station today?", known["on_shift"]),
        people("hr-certified", "Who is certified in rotating equipment maintenance?", known["rotating"]),
        people("hr-lockout", "Who at East Station is certified for lockout tagout?", known["lockout"]),
        people("hr-expired", "Whose certifications have already expired?", known["expired"]),
        people("hr-pending-leave", "Who has a pending leave request?", known["pending"]),
        people("hr-reports", "Who reports to Farah Rahimi?", where("manager", "Farah Rahimi"), ("Farah Rahimi",)),
        people("hr-contractors", "Which staff are contractors?", where("employment_type", "CONTRACTOR")),
        Case("hr-orders-only", "Which work orders are open?", (r"WO-6201", r"WO-6401", r"WO-6601", r"WO-5301"), agents=("hr",)),
        Case("hr-site", "Where does Hugo Marchetti work?", (r"East Station",), (r"(?:North|South|West|Central|Harbor) Station",)),
        Case("hr-sick", "Who is on sick leave today?", (SAYS_NO,), tuple(map(surname, everyone))),
        # Documents, from the PDFs in Azure storage. scripts/make_documents.py has their text.
        Case("doc-torque", "How tight must the bearing cap bolts of a compressor's drive-end bearing be?", (r"\b280\b", r"SOP-CP-004"), (r"\b210\b",)),
        Case("doc-interval", "How often should a compressor's drive-end bearing be inspected?", (r"\b8000\b",)),
        Case("doc-nozzle", "May a cracked gas turbine fuel nozzle be welded?", (r"\b(?:no|not|never)\b", r"replace"), (r"^yes\b",)),
        Case("doc-lock", "May I remove a colleague's lock after they have gone home?", (r"safety manager",)),
        Case("doc-last-time", "What did we learn the last time CP-201's drive-end bearing was replaced?", (r"align", r"5201")),
        Case("doc-missing", "What is the procedure for overhauling a gearbox?", (SAYS_NO,), (r"\b280\b", r"step 1")),
        Case("doc-draft", "How do I balance a compressor's rotor on site?", (SAYS_NO,), (r"trial weight", r"\b40 grams")),
        # More than one source
        Case("mix-repair-site", "Who at the site of CP-201 is certified to repair it?", able, (*not_there, lapsed)),
        Case("mix-what-and-who", "What is wrong with CP-201, and who is qualified to repair it?", (r"vibration", *able), (oil_pressure, lapsed)),
        Case("mix-on-shift", "Which people who may repair CP-201 are on shift at its site today?", tuple(map(surname, known["able_on_shift"])) or (SAYS_NO,), (*not_there, lapsed)),
        Case("mix-worked-before", "Who has worked on CP-201 before?", tuple(map(surname, known["worked_before"])), not_there),
        Case("mix-open-order", "Is there an open work order for CP-201, and who has it?", (r"WO-6201", r"\b(?:not|nobody|no one|unassigned|none|no)\b"), (rf"assigned to (?:{'|'.join(able)})",)),
        Case("mix-expired", "May Jonas Eriksen repair CP-201 today?", (r"expired|lapsed|not valid|no valid|no longer valid",), (r"^yes\b", r"\b(?:he|she|they|Eriksen) (?:may|can) (?!not)", r"Eriksen is (?:certified|qualified)")),
        Case("mix-on-leave", "GT-401 is in alarm. Who at its site may repair it, and are they available today?", (r"\bThorvald\b", r"leave|not available|unavailable"), (r"Moretti (?:is|may|can) (?!not|no)[^.;\n]*(?:qualified|certified|repair)",)),
        Case("asset-stopped", "Which machines are stopped?", (r"GT-501",), (r"(?:GT|CP)-(?!501)\d01",)),
        Case("mix-all-three", "CP-201 is in alarm. What is wrong, how do we fix it, and who at its site may do it today?", (r"vibration", r"SOP-CP-00[24]", *able), (oil_pressure, lapsed)),
        Case("mix-priority", "Which machines are in alarm, and what do their health scores mean we should do?", (r"CP-201", r"GT-401", r"24 hours", r"7 days")),
        Case("mix-turbine", "Who at North Station may repair GT-101?", (r"\bBrennholt\b", r"\bFarouqi\b"), (r"Halvorsen (?:is|may|can) (?!not)",)),
    ]  # fmt: skip
