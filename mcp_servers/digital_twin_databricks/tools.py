"""Staff, leave, shifts, certifications and work orders, from Databricks tables."""

import logging
from datetime import date
from typing import Annotated, Any, Literal

from anyio import to_thread
from fastmcp.exceptions import ToolError
from pydantic import Field

from . import tables

logger = logging.getLogger(__name__)
StaffName = Annotated[str | None, Field(max_length=100, description="All or part of a person's name")]
SITES = (
    "North Station", "South Station", "East Station", "West Station", "Central Station", "Harbor Station",
)  # fmt: skip
StaffSite = Annotated[
    str | None,
    Field(description=f"{', '.join(SITES)}. The same names as for machines. All when left out"),
]


def _known_site(site: str | None) -> str | None:
    """An empty list would look as if nobody works there."""
    wanted = (site or "").strip()
    if not wanted:
        return None
    for known in SITES:
        if known.lower() == wanted.lower():
            return known
    raise ToolError(f"No site has that name. The sites are {', '.join(SITES)}.")


async def _query(sql: str, **parameters: Any) -> list[dict[str, Any]]:
    if "site" in parameters:
        parameters["site"] = _known_site(parameters["site"])
    try:
        return await to_thread.run_sync(lambda: tables.query(sql, **parameters))
    except tables.NotConnected as error:
        raise ToolError(
            "Databricks tables aren't connected. Set DATABRICKS_WAREHOUSE_ID, or start "
            "mcp_servers/digital_twin_databricks/local.py and set DATABRICKS_MCP_URL."
        ) from error
    except tables.StillStarting as error:
        raise ToolError(
            "The Databricks SQL warehouse is still starting, so nothing was looked up. Ask again in a minute."
        ) from error
    except Exception as error:
        logger.exception("Databricks query failed")
        raise ToolError(f"Databricks couldn't answer ({type(error).__name__}).") from error


async def _certification_names() -> list[str]:
    return [row["name"] for row in await _query(tables.CERTIFICATION_NAMES)]


def _no_such_certification(names: list[str]) -> ToolError:
    return ToolError(
        f"No certification has that name, so this doesn't mean that nobody is qualified. They are: "
        f"{', '.join(names)}. Search again with the closest one, and say which one you used."
    )


async def search_staff(
    name: StaffName = None,
    site: StaffSite = None,
    department: Annotated[
        str | None, Field(description="All or part of its name, such as Maintenance")
    ] = None,
    job_title: Annotated[
        str | None, Field(description="All or part of it, such as technician. Contractor isn't a job title")
    ] = None,
    employment_type: Annotated[
        Literal["EMPLOYEE", "CONTRACTOR"] | None, Field(description="To find contractors, for example")
    ] = None,
    manager: Annotated[
        str | None,
        Field(
            max_length=100, description="All or part of a manager's name, for the people who report to them"
        ),
    ] = None,
    limit: Annotated[int, Field(ge=1, le=200)] = 100,
) -> list[dict[str, Any]]:
    """List staff with their job title, department, site, manager, and whether they are contractors. It has no contact details or pay."""
    return await _query(
        tables.STAFF,
        name=name,
        site=site,
        department=department,
        job_title=job_title,
        employment_type=employment_type,
        manager=manager,
        limit=limit,
    )


async def get_leave_requests(
    name: StaffName = None,
    site: StaffSite = None,
    status: Literal["APPROVED", "PENDING"] | None = None,
    start: Annotated[
        date | None, Field(description="Only leave that touches the days from here. Any time when left out")
    ] = None,
    days: Annotated[int, Field(ge=1, le=92, description="Number of days from start")] = 1,
    limit: Annotated[int, Field(ge=1, le=100)] = 20,
) -> list[dict[str, Any]]:
    """List annual, parental and training leave, latest request first. Sick leave is never included: say so."""
    first = start.isoformat() if start else None
    return await _query(
        tables.LEAVE, name=name, site=site, status=status, start=first, days=days, limit=limit
    )


async def get_shift_roster(
    name: StaffName = None,
    site: StaffSite = None,
    start: Annotated[date | None, Field(description="First day. Today when left out")] = None,
    days: Annotated[int, Field(ge=1, le=14)] = 1,
    on_call: bool | None = None,
    limit: Annotated[int, Field(ge=1, le=250)] = 250,
) -> list[dict[str, Any]]:
    """List which technicians and operators are on shift, day and night, and who is on call.

    Give both shifts, unless the question asks for only one. "Today" means both.
    An empty list can also mean that the roster doesn't cover those days.
    """
    first = (start or date.today()).isoformat()
    return await _query(
        tables.SHIFTS,
        start=first,
        days=days,
        name=name,
        site=site,
        on_call=on_call,
        limit=limit,
    )


async def find_certified_staff(
    name: StaffName = None,
    certification: Annotated[
        str | None,
        Field(
            max_length=100,
            description="Part of its name, such as lockout or rotating equipment. All when left out",
        ),
    ] = None,
    site: StaffSite = None,
    on_date: Annotated[date | None, Field(description="Day of the job. Today when left out")] = None,
    limit: Annotated[int, Field(ge=1, le=100)] = 50,
) -> list[dict[str, Any]]:
    """List active staff whose certification is still valid on a day. It doesn't say whether they are on shift.

    For who may repair a machine, use find_repair_staff instead: that needs several certifications at once.
    """
    day = (on_date or date.today()).isoformat()
    wanted = (certification or "").strip() or None
    found = await _query(
        tables.CERTIFIED, name=name, certification=wanted, site=site, on_date=day, limit=limit
    )
    if wanted and not found:  # Nobody has it, or there is no such certification?
        names = await _certification_names()
        if not any(wanted.lower() in known.lower() for known in names):
            raise _no_such_certification(names)
    return found


async def get_expiring_certifications(
    days: Annotated[int, Field(ge=0, le=365, description="How many days ahead to look")] = 30,
    name: StaffName = None,
    site: StaffSite = None,
    limit: Annotated[int, Field(ge=1, le=100)] = 50,
) -> list[dict[str, Any]]:
    """List active staff's certifications that expire soon or have already expired, oldest first."""
    today = date.today()
    found = await _query(
        tables.EXPIRING, today=today.isoformat(), days=days, name=name, site=site, limit=limit
    )
    return [row | {"expired": row["expiry_date"] < today.isoformat()} for row in found]


async def find_repair_staff(
    certifications: Annotated[
        list[str],
        Field(
            min_length=1,
            max_length=10,
            description="Full names of everything the machine's repair_certifications lists. A person must hold all of them",
        ),
    ],
    asset_id: Annotated[
        str | None, Field(description="The machine, such as CP-201, to see who worked on it before")
    ] = None,
    site: StaffSite = None,
    on_date: Annotated[date | None, Field(description="Day of the repair. Today when left out")] = None,
) -> dict[str, Any]:
    """Find who may repair a machine, and who may not and why. Use it too when the question is about one person.

    may_repair has the active staff with every certification valid that day, whether they are on shift, on call or on
    leave, and their earlier jobs on the machine. Nobody else may repair it. may_not_repair has those with only some of
    the certifications valid. Give the machine's site to get only the people who work there.
    """
    known = {name.lower(): name for name in await _certification_names()}
    wanted = {one.strip().lower() for one in certifications}
    if not wanted <= set(known):
        raise _no_such_certification(list(known.values()))
    day, names = (on_date or date.today()).isoformat(), "|".join(sorted(wanted))
    able = await _query(
        tables.REPAIR_STAFF,
        certifications=names,
        how_many=len(wanted),
        asset_id=(asset_id or "").strip(),
        site=site,
        on_date=day,
    )
    held = await _query(tables.HELD, certifications=names, name=None, site=site)
    needed = sorted(known[one] for one in wanted)
    return {
        "date": day,
        "needs_all_of": needed,
        "may_repair": able,
        "may_not_repair": _not_able(held, needed, {one["employee_id"] for one in able}, day),
        "rule": "Only the people in may_repair may repair it. Anyone else may not, even if they are on shift.",
    }


def _not_able(
    held: list[dict[str, Any]], needed: list[str], able: set[str], day: str
) -> list[dict[str, Any]]:
    """Who has some of the certifications, and what is wrong with the others. A gap without a reason invites a guess."""
    people: dict[str, dict[str, Any]] = {}
    for row in held:
        if row["employee_id"] not in able:
            one = people.setdefault(
                row["employee_id"], {"name": row["name"], "site": row["site"], "until": {}}
            )
            until = one["until"]
            until[row["certification"]] = max(row["expiry_date"], until.get(row["certification"], ""))
    return [
        {
            "employee_id": employee_id,
            "name": one["name"],
            "site": one["site"],
            "expired": [f"{name}, on {end}" for name, end in one["until"].items() if end < day],
            "never_had": [name for name in needed if name not in one["until"]],
        }
        for employee_id, one in people.items()
    ]


async def get_work_orders(
    asset_id: Annotated[
        str | None, Field(description="The machine, such as CP-201. All when left out")
    ] = None,
    status: Literal["OPEN", "IN_PROGRESS", "COMPLETED"] | None = None,
    name: StaffName = None,
    site: StaffSite = None,
    limit: Annotated[int, Field(ge=1, le=100)] = 50,
) -> list[dict[str, Any]]:
    """List maintenance work on machines, newest first: what was done, when, and who did it or has it now.

    An empty assigned_to means that nobody has the work order yet.
    """
    return await _query(
        tables.WORK_ORDERS,
        asset_id=(asset_id or "").strip() or None,
        status=status,
        name=name,
        site=site,
        limit=limit,
    )
