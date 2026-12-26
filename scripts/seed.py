"""Fills empty databases with made-up machines and their maintenance. Leaves data that is already there.

Needs POSTGRES_ADMIN_URL and POSTGRES_READER_PASSWORD. Fills MongoDB too if DIGITAL_TWIN_ADMIN_URI is set. To
fill only an Atlas cluster, use scripts/seed_digital_twin.py instead.
"""

import os
import random
from datetime import UTC, date, datetime, timedelta

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from pymongo import MongoClient

from scripts import seed_digital_twin as twin

TECHNICIANS = ["Morgan", "Priya", "Sam"]
LABOR_RATE = 95
# Number, name, fits, in stock, reorder level, unit cost, lead time in days
PARTS = [
    ("SP-1001", "Drive-end bearing pads, compressor", "compressor", 0, 1, 8400, 28),
    ("SP-1002", "Dry gas seal cartridge", "compressor", 1, 1, 46500, 84),
    ("SP-1003", "Lube oil filter", "compressor", 14, 6, 120, 5),
    ("SP-2001", "Drive-end bearing pads, turbine", "gas turbine", 2, 1, 9800, 35),
    ("SP-2002", "Inlet air filter set", "gas turbine", 5, 2, 2150, 14),
    ("SP-2003", "Fuel nozzle", "gas turbine", 3, 4, 5900, 42),
]
# Type, description, labor hours, part and quantity
JOBS = {
    "GT": [
        ("preventive", "Replace the inlet air filters", 6, ("SP-2002", 1)),
        ("inspection", "Borescope inspection of the hot section", 14, None),
        ("corrective", "Replace a worn fuel nozzle", 10, ("SP-2003", 1)),
    ],
    "CP": [
        ("preventive", "Change the lube oil filter", 3, ("SP-1003", 2)),
        ("inspection", "Check the coupling alignment", 8, None),
        ("corrective", "Repair a leaking lube oil fitting", 5, None),
    ],
}

SCHEMA = """
CREATE TABLE work_orders (
    work_order_id text PRIMARY KEY, asset_id text NOT NULL, site text NOT NULL, opened date NOT NULL,
    closed date, type text NOT NULL, status text NOT NULL, description text NOT NULL,
    technician text NOT NULL, labor_hours numeric(6,1) NOT NULL, labor_cost numeric(10,2) NOT NULL);
CREATE TABLE spare_parts (
    part_number text PRIMARY KEY, name text NOT NULL, fits text NOT NULL, in_stock int NOT NULL,
    reorder_level int NOT NULL, unit_cost numeric(10,2) NOT NULL, lead_time_days int NOT NULL);
CREATE TABLE work_order_parts (
    work_order_id text REFERENCES work_orders, part_number text REFERENCES spare_parts,
    quantity int NOT NULL, PRIMARY KEY (work_order_id, part_number));
CREATE INDEX ON work_orders (asset_id);
CREATE INDEX ON work_orders (opened);
"""


def make_maintenance(today: date) -> dict[str, list[tuple]]:
    rng = random.Random(7)  # The same values every time. Only the dates follow the clock.
    orders, used = [], []

    def add(asset_id, site, opened, closed, type_, status, description, hours, part):
        number = f"WO-{5001 + len(orders)}"
        orders.append((number, asset_id, site, opened, closed, type_, status, description,
                       rng.choice(TECHNICIANS), hours, hours * LABOR_RATE))  # fmt: skip
        if part:
            used.append((number, *part))

    for station, site in twin.SITES:
        for prefix, jobs in JOBS.items():
            for n in range(6):
                type_, description, hours, part = jobs[n % len(jobs)]
                opened = today - timedelta(days=330 - 55 * n + rng.randrange(20))
                closed = opened + timedelta(days=rng.randint(1, 6))
                add(f"{prefix}-{station}", site, opened, closed, type_, "closed", description, hours, part)
    # The failing compressor needs a part that takes longer to arrive than the machine is predicted to last.
    site = dict(twin.SITES)[twin.FAILING.split("-")[1]]
    add(f"{twin.FAILING}-BRG", site, today, None, "corrective", "waiting for parts",
        "Vibration and bearing temperature are rising. Replace the drive-end bearing pads.", 0,
        ("SP-1001", 1))  # fmt: skip
    add("GT-101", "North Station", today, None, "preventive", "open", "Replace the inlet air filters", 0,
        ("SP-2002", 1))  # fmt: skip
    return {"spare_parts": PARTS, "work_orders": orders, "work_order_parts": used}


def seed_mongodb() -> None:
    name = os.environ.get("DIGITAL_TWIN_DATABASE") or "digital_twin"
    with MongoClient(os.environ["DIGITAL_TWIN_ADMIN_URI"], serverSelectionTimeoutMS=20000) as client:
        database = client[name]
        added = twin.seed(database, twin.make_data(datetime.now(UTC)))
    print("MongoDB: added the machines." if added else "MongoDB already has data, so it was left as it is.")


def create_database(url: str) -> None:
    name = conninfo_to_dict(url)["dbname"]
    with psycopg.connect(
        make_conninfo(url, dbname="postgres"), connect_timeout=20, autocommit=True
    ) as server:
        if not server.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone():
            server.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))


def seed_postgres(data: dict[str, list[tuple]]) -> None:
    url = os.environ["POSTGRES_ADMIN_URL"]
    create_database(url)
    with psycopg.connect(url, connect_timeout=20) as connection:
        if connection.execute("SELECT to_regclass('public.work_orders')").fetchone()[0]:
            print("PostgreSQL already has data, so it was left as it is.")
            return
        connection.execute(SCHEMA)
        with connection.cursor() as cursor:
            for table, rows in data.items():
                values = sql.SQL(", ").join([sql.Placeholder()] * len(rows[0]))
                insert = sql.SQL("INSERT INTO {} VALUES ({})").format(sql.Identifier(table), values)
                cursor.executemany(insert, rows)
        # This account can read these three tables, and nothing else here.
        if not connection.execute("SELECT 1 FROM pg_roles WHERE rolname = 'mcp_reader'").fetchone():
            password = sql.Literal(os.environ["POSTGRES_READER_PASSWORD"])
            connection.execute(sql.SQL("CREATE ROLE mcp_reader LOGIN PASSWORD {}").format(password))
            connection.execute("ALTER ROLE mcp_reader SET default_transaction_read_only = on")
        connection.execute("GRANT SELECT ON work_orders, spare_parts, work_order_parts TO mcp_reader")
        print("PostgreSQL: added", ", ".join(f"{len(rows)} {table}" for table, rows in data.items()) + ".")


if __name__ == "__main__":
    if os.environ.get("DIGITAL_TWIN_ADMIN_URI"):
        seed_mongodb()
    seed_postgres(make_maintenance(datetime.now(UTC).date()))
