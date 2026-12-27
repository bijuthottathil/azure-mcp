"""Staff, leave, shifts and certifications, from Databricks tables."""

import logging
from datetime import date
from typing import Annotated, Any, Literal

from anyio import to_thread
from fastmcp.exceptions import ToolError
from pydantic import Field

from . import tables

logger = logging.getLogger(__name__)
StaffName = Annotated[str | None, Field(max_length=100, description="All or part of a person's name")]
SITES = ("Station Alpha", "Station Bravo", "Station Charlie")
StaffSite = Annotated[
    str | None,
    Field(description=f"Where staff work: {', '.join(SITES)}. Not a machine's site. All when left out"),
]


def _known_site(site: str | None) -> str | None:
    """Machines have other site names, and an empty list would look as if nobody works there."""
    wanted = (site or "").strip()
    if not wanted:
        return None
    for known in SITES:
        if known.lower() == wanted.lower():
            return known
    raise ToolError(
        f"No staff site has that name. The staff sites are {', '.join(SITES)}. It isn't known which of them "
        "serves a machine's site, so don't guess: leave site out to search all of them, and say where each person works."
    )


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
    shift_type: Literal["DAY", "NIGHT"] | None = None,
    on_call: bool | None = None,
    limit: Annotated[int, Field(ge=1, le=200)] = 50,
) -> list[dict[str, Any]]:
    """List which technicians and operators are on shift, and who is on call.

    An empty list can also mean that the roster doesn't cover those days.
    """
    first = (start or date.today()).isoformat()
    return await _query(
        tables.SHIFTS,
        start=first,
        days=days,
        name=name,
        site=site,
        shift_type=shift_type,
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
    """List active staff whose certification is still valid on a day. It doesn't say whether they are on shift."""
    day = (on_date or date.today()).isoformat()
    wanted = (certification or "").strip() or None
    found = await _query(
        tables.CERTIFIED, name=name, certification=wanted, site=site, on_date=day, limit=limit
    )
    if wanted and not found:  # Nobody has it, or there is no such certification?
        names = [row["name"] for row in await _query(tables.CERTIFICATION_NAMES)]
        if not any(wanted.lower() in known.lower() for known in names):
            raise ToolError(
                f"No certification has that name, so this doesn't mean that nobody is qualified. They are: "
                f"{', '.join(names)}. Search again with the closest one, and say which one you used. "
                "None is for a single machine."
            )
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
