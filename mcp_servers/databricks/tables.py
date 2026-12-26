"""Reads the equipment, alarm and work order tables in Unity Catalog, with Databricks Connect.

It runs on serverless compute, as whoever is signed in: the profile in DATABRICKS_CONFIG_PROFILE, for example.
Every statement is here. Values are always passed as parameters.
"""

import logging
import os
import re
import threading
from typing import Any

CATALOG = os.environ.get("DATABRICKS_CATALOG") or "eka_dev"
if not re.fullmatch(r"\w+", CATALOG):
    raise SystemExit("DATABRICKS_CATALOG may only hold letters, digits and underscores.")

# The raw events hold some rows twice, some without a known machine, and a few with unusual severities.
_EVENTS = f"""
    SELECT DISTINCT e.event_id, e.asset_id, e.alarm_code, c.description,
           CASE WHEN e.severity IN ('CRITICAL', 'HIGH', 'MEDIUM', 'LOW') THEN e.severity
                ELSE c.default_severity END AS severity,
           e.value, e.unit, e.event_ts, e.status, c.procedure_doc_id
    FROM {CATALOG}.ops.alarm_events e
    JOIN {CATALOG}.ops.equipment q ON q.asset_id = e.asset_id
    LEFT JOIN {CATALOG}.ops.alarm_codes c ON c.alarm_code = e.alarm_code
"""
_TIME = "date_format({0}, \"yyyy-MM-dd'T'HH:mm:ss'Z'\") AS {0}"

EQUIPMENT = f"""
    WITH events AS ({_EVENTS})
    SELECT q.asset_id, q.asset_type, q.site, q.model, CAST(q.install_date AS string) AS install_date,
           q.criticality, count_if(e.status = 'ACTIVE') AS active_alarms,
           count_if(e.status = 'ACTIVE' AND e.severity = 'CRITICAL') AS active_critical_alarms
    FROM {CATALOG}.ops.equipment q LEFT JOIN events e ON e.asset_id = q.asset_id
    WHERE (:asset_id IS NULL OR q.asset_id = :asset_id)
      AND (:site IS NULL OR lower(q.site) = lower(:site))
    GROUP BY ALL ORDER BY active_critical_alarms DESC, q.asset_id
"""
ALARM_EVENTS = f"""
    WITH events AS ({_EVENTS})
    SELECT event_id, asset_id, alarm_code, description, severity, value, unit, {_TIME.format("event_ts")},
           status, procedure_doc_id
    FROM events
    WHERE (:asset_id IS NULL OR asset_id = :asset_id) AND (:status IS NULL OR status = :status)
      AND (:severity IS NULL OR severity = :severity)
    ORDER BY events.event_ts DESC, event_id LIMIT :limit
"""
# technician_email is left out on purpose.
WORK_ORDERS = f"""
    SELECT work_order_id, asset_id, alarm_code, description, status, priority,
           {_TIME.format("created_at")}, {_TIME.format("closed_at")}
    FROM {CATALOG}.ops.work_orders w
    WHERE (:asset_id IS NULL OR asset_id = :asset_id) AND (:status IS NULL OR status = :status)
    ORDER BY w.created_at DESC, work_order_id LIMIT :limit
"""

logger = logging.getLogger(__name__)
_one_at_a_time = threading.Lock()


class NotConnected(Exception):
    """Databricks Connect isn't installed here."""


def _run(sql: str, parameters: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        from databricks.connect import DatabricksSession
    except ImportError as error:
        raise NotConnected from error
    session = DatabricksSession.builder.serverless(True).getOrCreate()
    try:
        session.conf.set("spark.sql.session.timeZone", "UTC")
        return [row.asDict() for row in session.sql(sql, args=parameters).collect()]
    except Exception:
        session.stop()  # The next try gets a new session.
        raise


def query(sql: str, **parameters: Any) -> list[dict[str, Any]]:
    with _one_at_a_time:
        try:
            return _run(sql, parameters)
        except NotConnected:
            raise
        except Exception:  # Databricks ends idle serverless sessions, so try once more.
            logger.warning("Databricks query failed, trying once more", exc_info=True)
            return _run(sql, parameters)
