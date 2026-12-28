"""Reads the HR tables in Unity Catalog, in one of two ways.

With DATABRICKS_WAREHOUSE_ID, on that SQL warehouse, as the service principal in DATABRICKS_HOST, DATABRICKS_CLIENT_ID
and DATABRICKS_CLIENT_SECRET. This is the way in Azure. Otherwise with Databricks Connect, on serverless compute, as
whoever is signed in: the profile in DATABRICKS_CONFIG_PROFILE, for example.
Every statement is here. Values are always passed as parameters.
"""

import logging
import os
import threading
from functools import cache
from typing import Any

# Emails and sick leave are left out of the HR answers on purpose.
HR = "digital_twin_hr.hr"
STAFF = f"""
    SELECT e.employee_id, concat_ws(' ', e.first_name, e.last_name) AS name, e.job_title, d.name AS department,
           e.site, e.employment_type, concat_ws(' ', m.first_name, m.last_name) AS manager
    FROM {HR}.employees e JOIN {HR}.departments d ON d.department_id = e.department_id
    LEFT JOIN {HR}.employees m ON m.employee_id = e.manager_id
    WHERE (:site IS NULL OR lower(e.site) = lower(:site))
      AND (:department IS NULL OR contains(lower(d.name), lower(:department)))
      AND (:job_title IS NULL OR contains(lower(e.job_title), lower(:job_title)))
      AND (:employment_type IS NULL OR e.employment_type = :employment_type)
      AND (:manager IS NULL OR contains(lower(concat_ws(' ', m.first_name, m.last_name)), lower(:manager)))
      AND (:name IS NULL OR contains(lower(concat_ws(' ', e.first_name, e.last_name)), lower(:name)))
    ORDER BY e.employee_id LIMIT :limit
"""
LEAVE = f"""
    SELECT l.leave_id, concat_ws(' ', e.first_name, e.last_name) AS name, e.site, l.leave_type,
           CAST(l.start_date AS string) AS start_date, CAST(l.end_date AS string) AS end_date, l.status,
           CAST(l.requested_on AS string) AS requested_on
    FROM {HR}.leave_requests l JOIN {HR}.employees e ON e.employee_id = l.employee_id
    WHERE l.leave_type <> 'SICK' AND (:site IS NULL OR lower(e.site) = lower(:site))
      AND (:status IS NULL OR l.status = :status)
      AND (:start IS NULL OR (l.end_date >= CAST(:start AS date)
                              AND l.start_date < date_add(CAST(:start AS date), :days)))
      AND (:name IS NULL OR contains(lower(concat_ws(' ', e.first_name, e.last_name)), lower(:name)))
    ORDER BY l.requested_on DESC, l.leave_id LIMIT :limit
"""
SHIFTS = f"""
    SELECT CAST(s.shift_date AS string) AS shift_date, s.shift_type, s.site, e.employee_id,
           concat_ws(' ', e.first_name, e.last_name) AS name, e.job_title, s.on_call
    FROM {HR}.shifts s JOIN {HR}.employees e ON e.employee_id = s.employee_id
    WHERE s.shift_date >= CAST(:start AS date) AND s.shift_date < date_add(CAST(:start AS date), :days)
      AND (:site IS NULL OR lower(s.site) = lower(:site))
      AND (:on_call IS NULL OR s.on_call = :on_call)
      AND (:name IS NULL OR contains(lower(concat_ws(' ', e.first_name, e.last_name)), lower(:name)))
    ORDER BY s.shift_date, s.site, s.shift_type, name LIMIT :limit
"""
_CERTIFICATIONS = f"""
    SELECT e.employee_id, concat_ws(' ', e.first_name, e.last_name) AS name, e.job_title, e.site,
           c.name AS certification, CAST(c.expiry_date AS string) AS expiry_date
    FROM {HR}.certifications c JOIN {HR}.employees e ON e.employee_id = c.employee_id
    WHERE e.status = 'ACTIVE' AND (:site IS NULL OR lower(e.site) = lower(:site))
      AND (:name IS NULL OR contains(lower(concat_ws(' ', e.first_name, e.last_name)), lower(:name)))
"""
CERTIFIED = f"""{_CERTIFICATIONS}
      AND c.expiry_date >= CAST(:on_date AS date)
      AND (:certification IS NULL OR contains(lower(c.name), lower(:certification)))
    ORDER BY certification, e.site, name LIMIT :limit
"""
# Also the expired ones, to say why somebody may not do a repair.
HELD = f"""{_CERTIFICATIONS}
      AND array_contains(split(lower(:certifications), '[|]'), lower(c.name))
    ORDER BY e.site, name, certification
"""
REPAIR_STAFF = f"""
    SELECT e.employee_id, concat_ws(' ', e.first_name, e.last_name) AS name, e.job_title, e.site,
           h.certifications, s.shift_type AS shift, coalesce(s.on_call, false) AS on_call,
           l.employee_id IS NOT NULL AS on_leave,
           CAST(w.jobs AS string) AS earlier_jobs_on_asset, CAST(w.latest AS string) AS latest_job_on_asset
    FROM {HR}.employees e
    JOIN (SELECT employee_id, concat_ws(', ', sort_array(collect_set(name))) AS certifications
          FROM {HR}.certifications
          WHERE expiry_date >= CAST(:on_date AS date) AND array_contains(split(lower(:certifications), '[|]'), lower(name))
          GROUP BY employee_id HAVING count(DISTINCT name) = :how_many) h ON h.employee_id = e.employee_id
    LEFT JOIN {HR}.shifts s ON s.employee_id = e.employee_id AND s.shift_date = CAST(:on_date AS date)
    LEFT JOIN (SELECT DISTINCT employee_id FROM {HR}.leave_requests
               WHERE leave_type <> 'SICK' AND status = 'APPROVED'
                 AND CAST(:on_date AS date) BETWEEN start_date AND end_date) l ON l.employee_id = e.employee_id
    LEFT JOIN (SELECT assigned_to, count(*) AS jobs, max(completed_on) AS latest FROM {HR}.work_orders
               WHERE status = 'COMPLETED' AND asset_id = upper(:asset_id) GROUP BY assigned_to) w
           ON w.assigned_to = e.employee_id
    WHERE e.status = 'ACTIVE' AND (:site IS NULL OR lower(e.site) = lower(:site))
    ORDER BY e.site, name
"""
WORK_ORDERS = f"""
    SELECT w.work_order_id, w.asset_id, w.site, w.work_type, w.priority, w.status, w.description,
           concat_ws(' ', e.first_name, e.last_name) AS assigned_to, CAST(w.opened_on AS string) AS opened_on,
           CAST(w.completed_on AS string) AS completed_on, CAST(w.labor_hours AS string) AS labor_hours
    FROM {HR}.work_orders w LEFT JOIN {HR}.employees e ON e.employee_id = w.assigned_to
    WHERE (:asset_id IS NULL OR w.asset_id = upper(:asset_id)) AND (:site IS NULL OR lower(w.site) = lower(:site))
      AND (:status IS NULL OR w.status = :status)
      AND (:name IS NULL OR contains(lower(concat_ws(' ', e.first_name, e.last_name)), lower(:name)))
    ORDER BY w.opened_on DESC, w.work_order_id LIMIT :limit
"""
CERTIFICATION_NAMES = f"SELECT DISTINCT name FROM {HR}.certifications ORDER BY name"
EXPIRING = f"""{_CERTIFICATIONS}
      AND c.expiry_date <= date_add(CAST(:today AS date), :days)
    ORDER BY c.expiry_date, name LIMIT :limit
"""

logger = logging.getLogger(__name__)
_one_at_a_time = threading.Lock()


class NotConnected(Exception):
    """There is no SQL warehouse, and Databricks Connect isn't installed here."""


class StillStarting(Exception):
    """The SQL warehouse didn't answer in time. A stopped one needs a while to start."""


@cache
def _client() -> Any:
    from databricks.sdk import WorkspaceClient

    return WorkspaceClient()


def _parameter(name: str, value: Any) -> Any:
    from databricks.sdk.service.sql import StatementParameterListItem

    if value is None:  # Without a value it is NULL.
        return StatementParameterListItem(name=name)
    if isinstance(value, bool):  # Before int, because a bool is one too.
        return StatementParameterListItem(name=name, value=str(value).lower(), type="BOOLEAN")
    return StatementParameterListItem(
        name=name, value=str(value), type="INT" if isinstance(value, int) else "STRING"
    )


def _run_on_warehouse(warehouse: str, sql: str, parameters: dict[str, Any]) -> list[dict[str, Any]]:
    from databricks.sdk.service.sql import (
        ColumnInfoTypeName,
        ExecuteStatementRequestOnWaitTimeout,
        StatementState,
    )

    statements = _client().statement_execution
    answer = statements.execute_statement(
        statement=sql,
        warehouse_id=warehouse,
        parameters=[_parameter(name, value) for name, value in parameters.items()],
        wait_timeout="50s",  # The longest it allows. The agents wait 60 seconds for a tool.
        on_wait_timeout=ExecuteStatementRequestOnWaitTimeout.CANCEL,
    )
    if answer.status.state == StatementState.CANCELED:
        raise StillStarting
    if answer.status.state != StatementState.SUCCEEDED:
        error = answer.status.error
        raise RuntimeError(f"The statement ended as {answer.status.state}: {error and error.message}")
    columns = answer.manifest.schema.columns or []
    rows, part = [], answer.result
    while part:
        rows += part.data_array or []
        if part.next_chunk_index is None:
            break
        part = statements.get_statement_result_chunk(answer.statement_id, part.next_chunk_index)
    # Every value comes as text. The statements here return only text and booleans.
    return [
        {
            column.name: value == "true"
            if column.type_name == ColumnInfoTypeName.BOOLEAN and value is not None
            else value
            for column, value in zip(columns, row, strict=True)
        }
        for row in rows
    ]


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
    if warehouse := os.environ.get("DATABRICKS_WAREHOUSE_ID"):
        return _run_on_warehouse(warehouse, sql, parameters)
    with _one_at_a_time:
        try:
            return _run(sql, parameters)
        except NotConnected:
            raise
        except Exception:  # Databricks ends idle serverless sessions, so try once more.
            logger.warning("Databricks query failed, trying once more", exc_info=True)
            return _run(sql, parameters)
