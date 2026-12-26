"""Fills an empty digital_twin database with made-up gas turbines and compressors.

Run `uv run python -m scripts.seed_digital_twin` and paste the connection string of a user who may write.
What you paste isn't shown or saved. Refuses to touch data that is already there.
None of this describes real equipment: the models, limits and readings are invented.
"""

import os
import random
import sys
from datetime import UTC, datetime, timedelta
from getpass import getpass

from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

DAYS = 7
SITES = [("101", "North Station"), ("201", "South Station")]
FAILING = "CP-201"  # Its vibration climbs past the alarm limit, so there is something to find.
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


def make_data(now: datetime) -> dict[str, list[dict]]:
    rng = random.Random(7)  # The same values every time. Only the dates follow the clock.
    end = now.replace(minute=0, second=0, microsecond=0)
    data: dict[str, list[dict]] = {"assets": [], "telemetry": [], "events": [], "predictions": []}

    def add(asset_id, parent_id, name, type_, site, **more):
        status = "alarm" if asset_id == FAILING else "running"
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
                    if machine == FAILING and sensor in ("vibration", "bearing_temp"):
                        value += (alarm * 1.08 - normal) * (hour / hours) ** 3
                    latest[sensor] = round(value, 2)
                    data["telemetry"].append(
                        {"ts": end - timedelta(hours=hours - hour), "value": latest[sensor], "unit": unit,
                         "meta": {"asset_id": machine, "sensor": sensor}}
                    )  # fmt: skip
            limits = {s: {"unit": u, "alarm": a, "trip": t} for s, (u, _, a, t) in sensors.items()}
            add(machine, train, f"{site} {type_}", type_, site, model=f"DEMO-{prefix}", design_limits=limits,
                current_state=latest, state_at=end)  # fmt: skip
            add(f"{machine}-BRG", machine, "Drive-end bearing", "bearing", site)
            if prefix == "CP":
                add(f"{machine}-SEAL", machine, "Dry gas seal", "seal", site)

            data["events"].append(
                {"asset_id": machine, "ts": end - timedelta(days=30), "type": "maintenance", "severity": "info",
                 "notes": "Planned inspection. No findings."}
            )  # fmt: skip
            for day in range(DAYS, -1, -1):
                worn = ((DAYS - day) / DAYS) ** 3 if machine == FAILING else 0
                data["predictions"].append(
                    {"asset_id": machine, "ts": end - timedelta(days=day), "model_version": "demo-1",
                     "health_score": round(96 - 58 * worn + rng.uniform(-1, 1), 1),
                     "remaining_life_days": round(400 - 379 * worn)}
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


def seed(database: Database, data: dict[str, list[dict]]) -> bool:
    """Returns False, and changes nothing, if any of the collections already holds something."""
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


def main() -> None:
    uri = os.environ.get("DIGITAL_TWIN_ADMIN_URI") or getpass("Connection string (not shown): ").strip()
    name = os.environ.get("DIGITAL_TWIN_DATABASE") or "digital_twin"
    data = make_data(datetime.now(UTC))
    try:
        with MongoClient(uri, serverSelectionTimeoutMS=20000) as client:
            added = seed(client[name], data)
    except (PyMongoError, ValueError) as error:
        # The driver's own message can repeat parts of the connection string.
        sys.exit(f"MongoDB refused or couldn't be reached ({type(error).__name__}). Check the user, the "
                 "password's special characters, and the Network Access list in Atlas.")  # fmt: skip
    if not added:
        sys.exit(f"{name} already has data, so it was left as it is.")
    print(f"{name}: added", ", ".join(f"{len(rows)} {kind}" for kind, rows in data.items()) + ".")


if __name__ == "__main__":
    main()
