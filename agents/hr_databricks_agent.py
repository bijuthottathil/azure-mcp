"""The hr agent. Its data is in Databricks tables, which it reaches through the gateway's databricks tools."""

import re
from collections import Counter
from datetime import date, timedelta
from typing import Any

from .asset_mongodb_agent import ASSET_ID, SITES
from .gateway_client import Gateway
from .specialist import Specialist

STAFF = re.compile(
    r"\b(?:who(?:'s)?\b|shifts?\b|roster|on[ -]call\b|staff|employee|certifi|qualified|technicians?\b|electricians?\b"
    r"|mechanics?\b|work orders?\b|operators\b|contractors?\b|departments?\b|managers?\b|people\b|personnel|crew|(?<!\d )hr\b"
    r"|on leave\b|leave requests?\b|(?:annual|parental|latest) leave\b|sick\b|vacation|salar|working (?:today|tonight|tomorrow))",
    re.IGNORECASE,
)
PRIVATE = re.compile(r"\b(?:sick|salar|paid\b|e-?mail|phone|hired?\b)", re.IGNORECASE)
LEAVE = re.compile(r"\b(?:leave|vacations?|holidays?)\b", re.IGNORECASE)
EXPIRY = ("expir", "renew", "lapse", "out of date")
ROSTER = re.compile(r"\b(?:shifts?|roster|on[ -]call|working|today|tonight|tomorrow)\b", re.IGNORECASE)
CERTIFICATES = (
    "lockout", "vibration analyst category", "rotating equipment maintenance", "gas turbine maintenance",
    "high voltage", "gas compression", "h2s", "first aid", "incident investigation",
)  # fmt: skip
# Word in the question: part of the job title.
TITLES = {
    "electric": "electrical", "mechanic": "mechanical", "instrument": "instrument", "technician": "technician",
    "operator": "operator", "engineer": "engineer", "analyst": "analyst", "advisor": "advisor",
    "manager": "manager",
}  # fmt: skip
DEPARTMENTS = {
    "maintenance": "Maintenance", "operations": "Operations", "reliability": "Reliability Engineering",
    "safety": "Health and Safety", "human resources": "Human Resources", "hr": "Human Resources",
}  # fmt: skip
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
DAY_MONTH = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)? ({'|'.join(MONTHS)})[a-z]*\b")
MONTH_DAY = re.compile(rf"\b({'|'.join(MONTHS)})[a-z]* (\d{{1,2}})(?:st|nd|rd|th)?\b")
CANT = "I can't answer that: the HR tools don't give sick leave, pay, hire dates or contact details."
HELP = (
    "I couldn't tell which staff information you want. I can say who is on shift, on call or on leave, who is certified, which "
    "certifications expire, who works at a site or in a department, and which work orders there are."
)


def when(text: str, today: date) -> tuple[date, int]:
    """The first day the question is about, and the number of days."""
    if match := re.search(r"\b\d{4}-\d{2}-\d{2}\b", text):
        return date.fromisoformat(match[0]), 1
    named = [(m[1], m[2]) for m in DAY_MONTH.finditer(text)] + [
        (m[2], m[1]) for m in MONTH_DAY.finditer(text)
    ]
    if named:
        number, month = int(named[0][0]), MONTHS.index(named[0][1]) + 1
        # No year is given, so take the nearest.
        near = [date(today.year + n, month, number) for n in (-1, 0, 1)]
        return min(near, key=lambda day: abs(day - today)), 1
    if "this month" in text:
        first = today.replace(day=1)
        return first, ((first + timedelta(days=31)).replace(day=1) - first).days
    if "next week" in text:
        return today + timedelta(days=7 - today.weekday()), 7
    if "week" in text:
        return today, 7
    if "tomorrow" in text:
        return today + timedelta(days=1), 1
    for number, name in enumerate(DAYS):
        if name in text:
            return today + timedelta(days=(number - today.weekday()) % 7), 1
    return today, 1


def directory(text: str, staff: list[dict[str, Any]], person: str | None, site: str | None) -> Any:
    if person and "report" in text:
        found = [one for one in staff if one["manager"] == person]
        return {"number of people": len(found), f"reports to {person}": found}
    if person:
        return {"staff": [one for one in staff if one["name"] == person]}

    titles = [title for word, title in TITLES.items() if re.search(rf"\b{word}", text)]
    department = next((name for word, name in DEPARTMENTS.items() if re.search(rf"\b{word}\b", text)), None)
    contractors = "contractor" in text
    if re.search(r"\bdepartments\b", text) and not department:
        return {"departments": [{"department": k, "staff": n} for k, n in Counter(
            one["department"] for one in staff).items()]}  # fmt: skip
    everyone = re.search(r"\b(?:how many|list|all|show|employees?|staff|people|works?(?! on\b))\b", text)
    # "Show HR data" names the subject, not the department.
    if not (titles or site or contractors or (department and "hr data" not in text) or everyone):
        return HELP
    if re.search(r"\bhr (?:data|information)\b", text):
        return HELP
    found = [
        one
        for one in staff
        if all(title in one["job_title"].lower() for title in titles)
        and (not site or one["site"] == site)
        and (not department or one["department"] == department)
        and (not contractors or one["employment_type"] == "CONTRACTOR")
    ]
    return {"number of people": len(found), "staff": found}


async def scripted(gateway: Gateway, task: str, _: str) -> Any:
    text = task.lower()
    if PRIVATE.search(task):
        return CANT
    if "work order" in text:
        machine = ASSET_ID.search(task)
        return {"work orders": await gateway.call(
            "databricks_get_work_orders", {"asset_id": machine[0]} if machine else {})}  # fmt: skip
    staff = await gateway.call("databricks_search_staff", {})
    person = next(
        (
            one["name"]
            for one in staff
            if re.search(rf"\b{re.escape(one['name'].split()[-1].lower())}\b", text)
        ),
        None,
    )
    site = next((site for site in SITES if site.lower() in text), None)
    arguments: dict[str, Any] = {k: v for k, v in (("name", person), ("site", site)) if v}
    certificate = next((name for name in CERTIFICATES if name in text), None)
    try:
        day, days = when(text, date.today())
    except ValueError:
        return "That date doesn't exist."

    if LEAVE.search(task):
        for status in ("pending", "approved"):
            if status in text:
                arguments["status"] = status.upper()
        title = "leave requests, latest first"
        if (day, days) != (date.today(), 1) or "today" in text or "on leave" in text:
            arguments |= {"start": day.isoformat(), "days": days}
            title = f"on leave from {day} for {days} days" if days > 1 else f"on leave on {day}"
        found = await gateway.call("databricks_get_leave_requests", arguments)
        return {f"{title} (sick leave isn't shown)": found}
    if person and ("certif" in text or "qualified" in text or any(word in text for word in EXPIRY)):
        one = {"name": person}
        return {
            f"valid certifications of {person}": await gateway.call("databricks_find_certified_staff", one),
            f"expired certifications of {person}": [
                row
                for row in await gateway.call("databricks_get_expiring_certifications", one | {"days": 0})
                if row["expired"]
            ],
        }
    if any(word in text for word in EXPIRY):
        found = await gateway.call("databricks_get_expiring_certifications", arguments)
        if "expired" in text:
            return {"expired certifications": [row for row in found if row["expired"]]}
        return {"certifications expired or expiring within 30 days": found}
    if certificate or "certif" in text or "qualified" in text:
        if certificate:
            arguments["certification"] = certificate
        found = await gateway.call(
            "databricks_find_certified_staff", arguments | {"on_date": day.isoformat()}
        )
        return {"certified staff": found}

    if ROSTER.search(task):
        if days > 14:  # The most the tool gives.
            day, days = date.today(), 14
        on_call = bool(re.search(r"\bon[ -]call\b", text))
        if on_call:
            arguments["on_call"] = True
        found = await gateway.call(
            "databricks_get_shift_roster", arguments | {"start": day.isoformat(), "days": days}
        )
        shift = "NIGHT" if "night" in text else "DAY" if "day shift" in text else None
        found = [one for one in found if shift in (None, one["shift_type"])]
        title = "on call" if on_call else "on shift"
        return {f"{title} from {day} for {days} days" if days > 1 else f"{title} on {day}": found}
    return directory(text, staff, person, site)


agent = Specialist(
    "hr",
    "You look up staff and work orders. Staff: who works where, their job, department and manager, leave requests, who is on shift "
    "or on call, who is certified for a job, and which certifications expire soon. Work orders: which are open, on which machine, "
    "and who has them. You also look up who may repair a machine. For that, use find_repair_staff with the machine's ID and site, and say for each person whether they are on shift, on call or on leave. Use it too when "
    "asked whether one person may repair a machine: only those in may_repair may, and may_not_repair says why others may not."
    " Give every person that a tool returns, and don't shorten lists. You can't see sick leave, pay or "
    "contact details.",
    scripted,
    title="Databricks agent",
    about="Staff: shifts, leave, certifications and work orders",
)
