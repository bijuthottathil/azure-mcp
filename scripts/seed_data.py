"""Makes connected, made-up data: machines for MongoDB, and staff and their work orders for Databricks.

    uv run python -m scripts.seed_data                     fill both, only where they are empty
    uv run python -m scripts.seed_data --replace           delete what is there first, after asking you
    uv run python -m scripts.seed_data --only databricks   one of them: mongodb or databricks

Three things link the two databases: the sites, the machine IDs in work_orders, and the certifications that a machine's
repair needs. Load both on the same day, because the dates follow the clock.

MongoDB: asks for the name and password of a database user who may write, and takes the cluster's address from
DIGITAL_TWIN_MONGODB_URI in .env. The password isn't shown or saved.
Databricks: uses your own sign-in, the DEFAULT profile, on the warehouse DATABRICKS_WAREHOUSE_ID from .env. The catalog
must exist.
None of this describes real equipment or people.
"""

import argparse
import os
import random
import sys
import time
from datetime import UTC, date, datetime, timedelta
from getpass import getpass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from dotenv import dotenv_values
from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import ConfigurationError, PyMongoError, ServerSelectionTimeoutError

DAYS = 30
SITES = [
    ("101", "North Station"), ("201", "South Station"), ("301", "East Station"),
    ("401", "West Station"), ("501", "Central Station"), ("601", "Harbor Station"),
]  # fmt: skip
FAILING = "CP-201"  # Its vibration climbs past the alarm limit, so there is something to find.
STOPPED = "GT-501"  # Off for a repair.
# In the last week: which sensors climb, how far compared with the alarm limit, and the health score and days left at the end.
WORSE = {
    FAILING: (("vibration", "bearing_temp"), 1.08, 38, 21),
    "GT-401": (("exhaust_temp",), 1.03, 61, 74),
    "CP-601": (("bearing_temp",), 0.95, 79, 190),  # Not in alarm yet.
}
# Sensor: unit, normal, alarm, trip
TURBINE = {
    "vibration": ("mm/s", 2.5, 7.0, 11.0),
    "bearing_temp": ("C", 78, 105, 120),
    "exhaust_temp": ("C", 510, 580, 610),
    "speed": ("rpm", 9400, 10100, 10400),
}
COMPRESSOR = {
    "vibration": ("mm/s", 2.2, 7.0, 11.0),
    "bearing_temp": ("C", 72, 105, 120),
    "discharge_pressure": ("bar", 84, 98, 105),
    "discharge_temp": ("C", 118, 150, 165),
}
REPAIR_CERTIFICATIONS = {
    "GT": ["Gas Turbine Maintenance", "Lockout Tagout"],
    "CP": ["Rotating Equipment Maintenance", "Lockout Tagout"],
}  # A person needs all of them.


def worn(day: float) -> float:
    """How far a machine that gets worse has come: 0 until the last week, and 1 at the end."""
    return max(0.0, (day - DAYS + 7) / 7) ** 3


def inspection_id(machine: str) -> str:
    """The work order in Databricks behind the maintenance event in MongoDB."""
    return f"WO-{'1' if machine.startswith('GT') else '2'}{machine[-3:]}"


def make_machines(now: datetime) -> dict[str, list[dict]]:
    rng = random.Random(7)  # The same values every time. Only the dates follow the clock.
    end = now.replace(minute=0, second=0, microsecond=0)
    data: dict[str, list[dict]] = {"assets": [], "telemetry": [], "events": [], "predictions": []}

    def add(asset_id, parent_id, name, type_, site, **more):
        status = "stopped" if asset_id == STOPPED else "running"
        if asset_id in WORSE and WORSE[asset_id][1] >= 1:
            status = "alarm"
        data["assets"].append(
            {"asset_id": asset_id, "parent_id": parent_id, "name": name, "type": type_, "site": site,
             "status": status, **more}
        )  # fmt: skip

    for number, site in SITES:
        train = f"TR-{number}"
        add(train, None, f"{site} compression train", "train", site)
        for prefix, type_, sensors in (("GT", "gas turbine", TURBINE), ("CP", "compressor", COMPRESSOR)):
            machine = f"{prefix}-{number}"
            latest = {}
            hours = DAYS * 24
            for sensor, (unit, normal, alarm, _) in sensors.items():
                for hour in range(hours + 1):
                    value = normal * rng.uniform(0.98, 1.02)
                    climbing, peak, *_ = WORSE.get(machine, ((), 0))
                    if sensor in climbing:
                        value += (alarm * peak - normal) * worn(hour / 24)
                    if machine == STOPPED and hour > hours - 48:
                        value = 0 if unit in ("mm/s", "rpm") else rng.uniform(20, 24)
                    latest[sensor] = round(value, 2)
                    data["telemetry"].append(
                        {"ts": end - timedelta(hours=hours - hour), "value": latest[sensor], "unit": unit,
                         "meta": {"asset_id": machine, "sensor": sensor}}
                    )  # fmt: skip
            limits = {s: {"unit": u, "alarm": a, "trip": t} for s, (u, _, a, t) in sensors.items()}
            add(machine, train, f"{site} {type_}", type_, site, model=f"DEMO-{prefix}", repair_certifications=REPAIR_CERTIFICATIONS[prefix], design_limits=limits,
                current_state=latest, state_at=end)  # fmt: skip
            add(f"{machine}-BRG", machine, "Drive-end bearing", "bearing", site)
            if prefix == "CP":
                add(f"{machine}-SEAL", machine, "Dry gas seal", "seal", site)

            data["events"].append(
                {"asset_id": machine, "ts": end - timedelta(days=30), "type": "maintenance", "severity": "info",
                 "work_order_id": inspection_id(machine), "notes": "Planned inspection. No findings."}
            )  # fmt: skip
            for day in range(DAYS, -1, -1):
                *_, score, left = WORSE.get(machine, (96, 400))
                share = worn(DAYS - day)
                data["predictions"].append(
                    {"asset_id": machine, "ts": end - timedelta(days=day), "model_version": "demo-1",
                     "health_score": round(96 - (96 - score) * share + rng.uniform(-1, 1), 1),
                     "remaining_life_days": round(400 - (400 - left) * share)}
                )  # fmt: skip

    for reading in data["telemetry"]:  # An alarm the first time each sensor passes its limit.
        meta = reading["meta"]
        alarm = (TURBINE if meta["asset_id"].startswith("GT") else COMPRESSOR)[meta["sensor"]][2]
        notes = f"{meta['sensor']} passed its alarm limit of {alarm} {reading['unit']}."
        raised = any(e["asset_id"] == meta["asset_id"] and e["notes"] == notes for e in data["events"])
        if reading["value"] >= alarm and not raised:
            data["events"].append(
                {"asset_id": meta["asset_id"], "ts": reading["ts"], "type": "alarm", "severity": "high",
                 "notes": notes}
            )  # fmt: skip
    return data


HR = "digital_twin_hr.hr"
TABLES = {
    "departments": """department_id STRING NOT NULL, name STRING, cost_center STRING,
        manager_id STRING COMMENT 'employee_id of the manager'""",
    "employees": """employee_id STRING NOT NULL, first_name STRING, last_name STRING, email STRING COMMENT 'Personal data',
        job_title STRING, department_id STRING, manager_id STRING, site STRING COMMENT 'Where the person works',
        hire_date DATE, employment_type STRING COMMENT 'EMPLOYEE or CONTRACTOR', status STRING COMMENT 'ACTIVE or ON_LEAVE'""",
    "certifications": """certification_id STRING NOT NULL, employee_id STRING NOT NULL, name STRING, issued_date DATE,
        expiry_date DATE""",
    "leave_requests": """leave_id STRING NOT NULL, employee_id STRING NOT NULL,
        leave_type STRING COMMENT 'ANNUAL, SICK, PARENTAL or TRAINING. SICK is sensitive', start_date DATE,
        end_date DATE COMMENT 'Last day, included', status STRING COMMENT 'APPROVED or PENDING', requested_on DATE""",
    "shifts": """shift_id STRING NOT NULL, employee_id STRING NOT NULL, site STRING, shift_date DATE,
        shift_type STRING COMMENT 'DAY or NIGHT', hours INT, on_call BOOLEAN""",
    "work_orders": """work_order_id STRING NOT NULL, asset_id STRING NOT NULL COMMENT 'The machine, as in MongoDB',
        site STRING, assigned_to STRING COMMENT 'employee_id. Empty when nobody has it yet', work_type STRING,
        priority STRING COMMENT 'LOW, MEDIUM or HIGH', status STRING COMMENT 'OPEN, IN_PROGRESS or COMPLETED',
        description STRING, opened_on DATE, completed_on DATE, labor_hours INT""",
}
ROSTER_BEFORE, ROSTER_AFTER = 30, 90  # Days before and after today.

# First and last name, for each site: three mechanical technicians, an electrical and an instrument technician, and
# three operators. The first two mechanics may repair every machine.
CREWS = {
    "North Station": ["Oskar Brennholt", "Leila Farouqi", "Tomas Halvorsen", "Ines Carvalho", "Ravi Subramani",
                      "Greta Lindholm", "Kofi Asantewa", "Maya Rosenthal"],
    "South Station": ["Priya Venkatesan", "Mateo Villanueva", "Jonas Eriksen", "Amara Okonkwo", "Dmitri Volkov",
                      "Hannah Fitzgerald", "Yusuf Demirci", "Clara Beaumont"],
    "East Station": ["Nadia Kowalczyk", "Samuel Adeyemi", "Elin Bergqvist", "Hugo Marchetti", "Aiko Tanabe",
                     "Liam Gallagher", "Rosa Quintero", "Viktor Petrenko"],
    "West Station": ["Magnus Thorvald", "Bianca Moretti", "Owen Llewellyn", "Fatima Zahrani", "Pavel Novotny",
                     "Celeste Dubois", "Kenji Watanabe", "Ruth Abernathy"],
    "Central Station": ["Isabel Montoya", "Emeka Nwosu", "Lars Johansson", "Chiara Lombardi", "Arjun Malhotra",
                        "Simone Lefebvre", "Tobias Richter", "Noor Haddad"],
    "Harbor Station": ["Andrei Popescu", "Grace Mutasa", "Finn Gustafsson", "Lucia Ferreira", "Minh Tran",
                       "Olga Sokolova", "Diego Salazar", "Harriet Winslow"],
}  # fmt: skip
CREW_JOBS = [
    ("Senior Mechanical Technician", "D-MNT"), ("Mechanical Technician", "D-MNT"), ("Mechanical Technician", "D-MNT"),
    ("Electrical Technician", "D-MNT"), ("Instrument Technician", "D-MNT"), ("Control Room Operator", "D-OPS"),
    ("Control Room Operator", "D-OPS"), ("Field Operator", "D-OPS"),
]  # fmt: skip
DEPARTMENTS = [
    ("D-OPS", "Operations", "CC-100", "Beatrix Vandermeer", "Operations Manager"),
    ("D-MNT", "Maintenance", "CC-200", "Callum Mackenzie", "Maintenance Manager"),
    ("D-ENG", "Reliability Engineering", "CC-300", "Farah Rahimi", "Reliability Manager"),
    ("D-HSE", "Health and Safety", "CC-400", "Edwin Castellanos", "Safety Manager"),
    ("D-HR", "Human Resources", "CC-500", "Sofia Papadakis", "HR Manager"),
]
OTHERS = [
    ("Wei Zhang", "Vibration Analyst", "D-ENG", "North Station"),
    ("Anneke Hofstra", "Rotating Equipment Engineer", "D-ENG", "South Station"),
    ("Tariq Benali", "Safety Advisor", "D-HSE", "East Station"),
    ("Ximena Delgado", "Reliability Engineer", "D-ENG", "West Station"),
    ("Bram Koopman", "Rotating Equipment Engineer", "D-ENG", "Central Station"),
    ("Selma Ibrahimovic", "Safety Advisor", "D-HSE", "Harbor Station"),
    ("Patrick Donnelly", "HR Advisor", "D-HR", "Central Station"),
]
CONTRACTORS = {
    "Dmitri Volkov",
    "Rosa Quintero",
    "Elin Bergqvist",
    "Pavel Novotny",
    "Finn Gustafsson",
    "Noor Haddad",
}
LAPSED = "Jonas Eriksen"  # Works where the failing machine is, but may not repair it: one certification has expired.
# At West Station one person may repair the turbine in alarm, but is on leave. The other's certification has expired.
AWAY, LAPSED_WEST = "Magnus Thorvald", "Bianca Moretti"
# What was done, on which kind of machine, how it is filed, and the hours it took.
HISTORY = [
    ("GT", "INSPECTION", "LOW", "Borescope inspection. Light deposits, within limits.", 8),
    ("GT", "REPAIR", "MEDIUM", "Washed the compressor section offline.", 6),
    ("GT", "REPLACEMENT", "MEDIUM", "Replaced the inlet air filters.", 5),
    ("GT", "REPAIR", "HIGH", "Repaired an exhaust thermocouple that gave wrong readings.", 7),
    ("GT", "REPLACEMENT", "HIGH", "Replaced the fuel control valve after unstable speed.", 16),
    ("CP", "INSPECTION", "LOW", "Checked the alignment and the coupling. No findings.", 6),
    ("CP", "REPLACEMENT", "LOW", "Changed the lubricating oil and its filter.", 4),
    ("CP", "REPAIR", "MEDIUM", "Balanced the rotor after rising vibration.", 20),
    ("CP", "REPAIR", "MEDIUM", "Repaired a leak in the seal gas line.", 9),
    ("CP", "REPLACEMENT", "HIGH", "Replaced the discharge temperature sensor.", 3),
]


def make_staff(now: datetime, today: date) -> dict[str, list[dict[str, Any]]]:
    rng = random.Random(11)
    data: dict[str, list[dict[str, Any]]] = {name: [] for name in TABLES}
    ids: dict[str, str] = {}

    def day(offset: int) -> date:
        return today + timedelta(days=offset)

    def employ(name: str, job: str, department: str, manager: str | None, site: str) -> None:
        first, last = name.split()
        ids[name] = f"E-{2001 + len(ids)}"
        data["employees"].append(
            {"employee_id": ids[name], "first_name": first, "last_name": last,
             "email": f"{first}.{last}@example.com".lower(), "job_title": job, "department_id": department,
             "manager_id": manager and ids[manager], "site": site, "hire_date": day(-rng.randint(400, 4000)),
             "employment_type": "CONTRACTOR" if name in CONTRACTORS else "EMPLOYEE", "status": "ACTIVE"}
        )  # fmt: skip

    head = {}
    for number, (department, title, cost_center, boss, job) in enumerate(DEPARTMENTS):
        employ(boss, job, department, DEPARTMENTS[0][3] if number else None, "North Station")
        head[department] = boss
        data["departments"].append(
            {"department_id": department, "name": title, "cost_center": cost_center, "manager_id": ids[boss]}
        )
    for site, crew in CREWS.items():
        for name, (job, department) in zip(crew, CREW_JOBS, strict=True):
            employ(name, job, department, head[department], site)
    for name, job, department, site in OTHERS:
        employ(name, job, department, head[department], site)

    def certify(name: str, certification: str, expires: int | None = None) -> None:
        end = day(expires if expires is not None else rng.randint(60, 700))
        data["certifications"].append(
            {"certification_id": f"C-{1001 + len(data['certifications'])}", "employee_id": ids[name],
             "name": certification, "issued_date": end - timedelta(days=1095), "expiry_date": end}
        )  # fmt: skip

    for senior, mechanic, junior, electrical, instrument, *operators in CREWS.values():
        for name in (senior, mechanic):
            certify(name, "Rotating Equipment Maintenance")
            certify(name, "Gas Turbine Maintenance", -10 if name == LAPSED_WEST else None)
            certify(name, "Lockout Tagout")
        if junior == LAPSED:
            certify(junior, "Rotating Equipment Maintenance")
            certify(junior, "Lockout Tagout", -20)
        else:
            certify(junior, "Lockout Tagout")
        certify(electrical, "High Voltage Safety", 12 if electrical == "Ines Carvalho" else None)
        certify(electrical, "Lockout Tagout")
        certify(instrument, "H2S Awareness")
        for name in operators:
            certify(name, "Gas Compression Operations", 25 if name == "Yusuf Demirci" else None)
        certify(operators[0], "First Aid", -45 if operators[0] == "Liam Gallagher" else None)
    certify("Wei Zhang", "Vibration Analyst Category II")
    certify("Anneke Hofstra", "Rotating Equipment Maintenance")
    certify("Bram Koopman", "Rotating Equipment Maintenance", 28)
    certify("Ximena Delgado", "Vibration Analyst Category II", -75)
    certify("Tariq Benali", "Incident Investigation")
    certify("Selma Ibrahimovic", "Incident Investigation")
    certify("Selma Ibrahimovic", "First Aid")
    certify("Edwin Castellanos", "Incident Investigation")

    away: set[tuple[str, date]] = set()

    def leave(name: str, kind: str, start: int, days: int, status: str = "APPROVED") -> None:
        data["leave_requests"].append(
            {"leave_id": f"L-{1001 + len(data['leave_requests'])}", "employee_id": ids[name], "leave_type": kind,
             "start_date": day(start), "end_date": day(start + days - 1), "status": status,
             "requested_on": day(min(start, 0) - rng.randint(1, 30) if kind != "SICK" else start)}
        )  # fmt: skip
        if status == "APPROVED":
            away.update((name, day(start + n)) for n in range(days))

    leave("Maya Rosenthal", "PARENTAL", -40, 120)
    leave("Aiko Tanabe", "ANNUAL", -2, 7)
    leave(AWAY, "ANNUAL", -3, 14)
    leave("Tomas Halvorsen", "ANNUAL", 9, 5)
    leave("Samuel Adeyemi", "TRAINING", 16, 3)
    leave("Clara Beaumont", "ANNUAL", 20, 10)
    leave("Greta Lindholm", "ANNUAL", 30, 5, "PENDING")
    leave("Mateo Villanueva", "ANNUAL", 24, 7, "PENDING")
    leave("Hugo Marchetti", "TRAINING", 12, 2, "PENDING")
    leave("Hannah Fitzgerald", "SICK", -6, 3)
    leave("Ravi Subramani", "SICK", -25, 2)
    leave("Wei Zhang", "ANNUAL", -60, 10)
    leave("Sofia Papadakis", "ANNUAL", -30, 5)
    leave("Callum Mackenzie", "ANNUAL", 40, 7)
    leave("Finn Gustafsson", "ANNUAL", 5, 4)
    leave("Emeka Nwosu", "ANNUAL", 35, 7, "PENDING")
    # Everyone else but the mechanics: some leave earlier in the year, and some later on.
    asked = {name for name, *_ in away} | {name for crew in CREWS.values() for name in crew[:3]}
    for number, name in enumerate(name for name in ids if name not in asked):
        leave(name, "ANNUAL", -rng.randint(60, 320), rng.randint(3, 12))
        if number % 3 == 0:
            leave(name, "TRAINING" if number % 2 else "ANNUAL", rng.randint(41, 85), rng.randint(2, 6))
    next(e for e in data["employees"] if e["last_name"] == "Rosenthal")["status"] = "ON_LEAVE"

    for offset in range(-ROSTER_BEFORE, ROSTER_AFTER + 1):
        when = day(offset)
        for site, crew in CREWS.items():
            working: set[str] = set()
            # Each mechanic and operator works a day, then a night, then is off. Someone away is replaced.
            for pool, turn, kind, on_call in (
                (crew[:3], 0, "DAY", False), (crew[:3], 2, "NIGHT", True), (crew[3:5], 0, "DAY", False),
                (crew[5:], 0, "DAY", False), (crew[5:], 2, "NIGHT", False),
            ):  # fmt: skip
                start = when.toordinal() + turn
                order = [pool[(start + n) % len(pool)] for n in range(len(pool))]
                name = next((n for n in order if n not in working and (n, when) not in away), None)
                if name is None:
                    continue
                working.add(name)
                data["shifts"].append(
                    {"shift_id": f"S-{10001 + len(data['shifts'])}", "employee_id": ids[name], "site": site,
                     "shift_date": when, "shift_type": kind, "hours": 12, "on_call": on_call}
                )  # fmt: skip

    def order(id: str, asset: str, who: str | None, kind: str, priority: str, status: str, text: str,
              opened: date, took: int | None = None, hours: int | None = None) -> None:  # fmt: skip
        data["work_orders"].append(
            {"work_order_id": id, "asset_id": asset, "site": dict(SITES)[asset[-3:]],
             "assigned_to": who and ids[who], "work_type": kind, "priority": priority, "status": status,
             "description": text, "opened_on": opened,
             "completed_on": opened + timedelta(days=took) if took is not None else None, "labor_hours": hours}
        )  # fmt: skip

    end = now.replace(minute=0, second=0, microsecond=0)
    for number, site in SITES:
        senior, mechanic = CREWS[site][:2]
        for machine, who in ((f"GT-{number}", mechanic), (f"CP-{number}", senior)):
            order(inspection_id(machine), machine, who, "INSPECTION", "LOW", "COMPLETED",
                  "Planned inspection. No findings.", (end - timedelta(days=30)).date(), 0, 4)  # fmt: skip
        order(f"WO-3{number}", f"CP-{number}", mechanic, "REPLACEMENT", "MEDIUM", "COMPLETED",
              "Replaced the dry gas seal.", day(-330), 2, 24)  # fmt: skip
        order(f"WO-4{number}", f"GT-{number}", senior, "REPAIR", "MEDIUM", "COMPLETED",
              "Cleaned the fuel nozzles after uneven exhaust temperatures.", day(-190), 1, 10)  # fmt: skip
        for machine in (f"GT-{number}", f"CP-{number}"):
            fitting = [job for job in HISTORY if job[0] == machine[:2]]
            for turn in range(10):
                _, kind, priority, text, hours = fitting[(turn + int(number[0])) % len(fitting)]
                opened = day(-60 - 65 * turn - rng.randint(0, 40))
                order(f"WO-{7001 + sum(o['work_order_id'] >= 'WO-7' for o in data['work_orders'])}", machine,
                      rng.choice((senior, mechanic)), kind, priority, "COMPLETED", text, opened, rng.randint(0, 3),
                      hours + rng.randint(-1, 2))  # fmt: skip
    order("WO-5201", "CP-201", "Priya Venkatesan", "REPAIR", "HIGH", "COMPLETED",
          "Replaced the drive-end bearing after rising vibration.", day(-150), 3, 30)  # fmt: skip
    order(
        "WO-5101",
        "CP-101",
        "Oskar Brennholt",
        "REPAIR",
        "LOW",
        "IN_PROGRESS",
        "Replacing a worn oil filter.",
        day(-1),
    )
    order(
        "WO-5301",
        "GT-301",
        "Samuel Adeyemi",
        "INSPECTION",
        "LOW",
        "OPEN",
        "Planned borescope inspection.",
        day(-3),
    )
    order("WO-5501", STOPPED, "Isabel Montoya", "REPLACEMENT", "HIGH", "IN_PROGRESS",
          "Stopped to replace a cracked fuel nozzle.", day(-2))  # fmt: skip
    order(
        "WO-6401",
        "GT-401",
        None,
        "REPAIR",
        "HIGH",
        "OPEN",
        "Exhaust temperature is past its alarm limit.",
        today,
    )
    order("WO-6601", "CP-601", "Andrei Popescu", "INSPECTION", "MEDIUM", "OPEN",
          "Check the drive-end bearing: its temperature is rising.", day(-1))  # fmt: skip
    order("WO-6201", "CP-201", None, "REPAIR", "HIGH", "OPEN",
          "Vibration and bearing temperature are past their alarm limits.", today)  # fmt: skip
    return data


def make_data(now: datetime, today: date | None = None) -> dict[str, dict[str, list[dict[str, Any]]]]:
    return {"mongodb": make_machines(now), "databricks": make_staff(now, today or now.astimezone().date())}


def seed(database: Database, data: dict[str, list[dict]], replace: bool = False) -> bool:
    """Returns False, and changes nothing, if any of the collections already holds something. Or empties them first."""
    if replace:
        for name in data:
            database.drop_collection(name)
    existing = {c["name"]: c.get("type") for c in database.list_collections()}
    if any(name in existing and database[name].find_one() for name in data):
        return False
    if "telemetry" not in existing:
        options = {"timeField": "ts", "metaField": "meta"}
        database.create_collection("telemetry", timeseries=options)
    elif existing["telemetry"] != "timeseries":
        raise SystemExit("telemetry exists but isn't a time-series collection. Nothing was added.")
    database.assets.create_index("asset_id", unique=True)
    database.assets.create_index("parent_id")
    database.telemetry.create_index([("meta.asset_id", 1), ("meta.sensor", 1), ("ts", -1)])
    database.events.create_index([("asset_id", 1), ("ts", -1)])
    database.predictions.create_index([("asset_id", 1), ("ts", -1)])
    for name, documents in data.items():
        database[name].insert_many(documents)
    return True


def literal(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool | int):
        return str(value).upper()
    if isinstance(value, date):
        return f"DATE '{value.isoformat()}'"
    if "'" in value or "\\" in value:
        raise ValueError("Quotes and backslashes aren't supported in the made-up data.")
    return f"'{value}'"


class Warehouse:
    def __init__(self) -> None:
        from databricks.sdk import WorkspaceClient

        settings = dotenv_values(Path(__file__).parents[1] / ".env")
        self.id = settings.get("DATABRICKS_WAREHOUSE_ID") or sys.exit("Set DATABRICKS_WAREHOUSE_ID in .env.")
        profile = os.environ.get("DATABRICKS_CONFIG_PROFILE", "DEFAULT")
        self.api = WorkspaceClient(profile=profile).statement_execution

    def run(self, sql: str) -> list[list[str]]:
        answer = self.api.execute_statement(statement=sql, warehouse_id=self.id, wait_timeout="50s")
        while answer.status.state.value in ("PENDING", "RUNNING"):
            time.sleep(2)
            answer = self.api.get_statement(answer.statement_id)
        if answer.status.state.value != "SUCCEEDED":
            sys.exit(f"Databricks refused: {answer.status.error and answer.status.error.message}")
        return (answer.result and answer.result.data_array) or []


def tables_hold_data(warehouse: Warehouse) -> bool:
    there = {row[1] for row in warehouse.run(f"SHOW TABLES IN {HR}")}
    return any(warehouse.run(f"SELECT 1 FROM {HR}.{name} LIMIT 1") for name in TABLES if name in there)


def load_tables(warehouse: Warehouse, data: dict[str, list[dict[str, Any]]]) -> None:
    """Overwrites the rows of each table. The tables stay, so Databricks keeps their earlier versions for a while."""
    for name, columns in TABLES.items():
        warehouse.run(f"CREATE TABLE IF NOT EXISTS {HR}.{name} ({columns})")
        rows = ", ".join(f"({', '.join(map(literal, row.values()))})" for row in data[name])
        warehouse.run(f"INSERT OVERWRITE {HR}.{name} ({', '.join(data[name][0])}) VALUES {rows}")


def writer_uri() -> str:
    """The address in .env, with another user: the one there may only read."""
    if uri := os.environ.get("DIGITAL_TWIN_ADMIN_URI"):
        return uri
    known = dotenv_values(Path(__file__).parents[1] / ".env").get("DIGITAL_TWIN_MONGODB_URI") or ""
    scheme, _, rest = known.partition("://")
    host = rest.rpartition("@")[2]
    if not host:
        return getpass("MongoDB connection string of a user who may write (not shown): ").strip()
    user = input("MongoDB user who may write, as Atlas shows it: ").strip()
    password = getpass(f"Password for {user} (not shown): ").strip()
    if not user or not password:
        sys.exit("Nothing was changed: a user and a password are needed.")
    return f"{scheme}://{quote(user, safe='')}:{quote(password, safe='')}@{host}"


def explain(error: Exception) -> str:
    """The driver's own message can repeat parts of the connection string, so it isn't shown."""
    code = getattr(error, "code", None)
    if code == 13 or "not allowed to do action" in str(error):
        return "That user may not write to this database. In Atlas, give it readWrite on it."
    if code in (18, 8000):
        return "MongoDB doesn't accept that user and password."
    if isinstance(error, ServerSelectionTimeoutError):
        return (
            "MongoDB couldn't be reached. Check that Atlas's Network Access list has this computer's address."
        )
    if isinstance(error, ConfigurationError | ValueError):
        return "The cluster's address in the connection string is wrong or can't be found."
    return f"MongoDB refused ({type(error).__name__})."


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--replace", action="store_true")
    parser.add_argument("--only", choices=["mongodb", "databricks"])
    parser.add_argument("--yes", action="store_true", help="with --replace: don't ask")
    given = parser.parse_args()
    targets = [given.only] if given.only else ["mongodb", "databricks"]
    database = os.environ.get("DIGITAL_TWIN_DATABASE") or "digital_twin"
    data = make_data(datetime.now(UTC))

    uri = ""
    if "mongodb" in targets:
        uri = writer_uri()
        try:
            with MongoClient(uri, serverSelectionTimeoutMS=20000) as client:
                client[database].command("ping")
        except (PyMongoError, ValueError) as error:
            sys.exit(f"{explain(error)} Nothing was changed.")
    if given.replace and not given.yes:
        places = {"mongodb": f"{', '.join(data['mongodb'])} in MongoDB {database}", "databricks": f"{', '.join(TABLES)} in Databricks {HR}"}  # fmt: skip
        print("This deletes everything in:\n  " + "\n  ".join(places[one] for one in targets))
        if input("Type replace to go on: ").strip() != "replace":
            sys.exit("Nothing was changed.")

    # MongoDB first: it is the one that needs a password, so a wrong one stops this before anything changes.
    if "mongodb" in targets:
        try:
            with MongoClient(uri, serverSelectionTimeoutMS=20000) as client:
                added = seed(client[database], data["mongodb"], given.replace)
        except (PyMongoError, ValueError) as error:
            sys.exit(explain(error))
        if not added:
            sys.exit(
                f"MongoDB {database} already has data, so nothing was changed. Use --replace to delete it first."
            )
        report(f"MongoDB {database}", data["mongodb"])
    if "databricks" in targets:
        warehouse = Warehouse()
        if not given.replace and tables_hold_data(warehouse):
            sys.exit(
                f"Databricks {HR} already has data, so it was left as it is. Use --replace to delete it first."
            )
        load_tables(warehouse, data["databricks"])
        report(f"Databricks {HR}", data["databricks"])


def report(where: str, data: dict[str, list[Any]]) -> None:
    print(f"{where}: added", ", ".join(f"{len(rows)} {kind}" for kind, rows in data.items()) + ".")


if __name__ == "__main__":
    main()
