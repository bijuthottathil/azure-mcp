"""Every SQL statement the agents can cause to run. Values are always passed as parameters."""

# A machine's work orders include those of its own parts: CP-201 also finds CP-201-BRG.
WORK_ORDERS = """
    SELECT work_order_id, asset_id, site, opened, closed, type, status, description
    FROM work_orders
    WHERE (%(asset_id)s::text IS NULL OR asset_id = %(asset_id)s OR starts_with(asset_id, %(asset_id)s || '-'))
      AND (%(status)s::text IS NULL OR status = %(status)s)
      AND opened BETWEEN COALESCE(%(start)s::date, '-infinity') AND COALESCE(%(end)s::date, 'infinity')
    ORDER BY opened DESC, work_order_id
    LIMIT %(limit)s
"""

WORK_ORDER = """
    SELECT work_order_id, asset_id, site, opened, closed, type, status, description, technician,
           labor_hours, labor_cost
    FROM work_orders WHERE work_order_id = %(work_order_id)s
"""

WORK_ORDER_PARTS = """
    SELECT p.part_number, p.name, u.quantity, p.unit_cost, p.in_stock, p.lead_time_days
    FROM work_order_parts u JOIN spare_parts p USING (part_number)
    WHERE u.work_order_id = %(work_order_id)s ORDER BY p.part_number
"""

SPARE_PARTS = """
    SELECT part_number, name, fits, in_stock, reorder_level, unit_cost, lead_time_days
    FROM spare_parts
    WHERE (%(name)s::text IS NULL OR strpos(lower(name), lower(%(name)s)) > 0)
      AND (%(fits)s::text IS NULL OR lower(fits) = lower(%(fits)s))
      AND (NOT %(low_stock_only)s OR in_stock <= reorder_level)
    ORDER BY part_number
"""

_COSTS = """
    WITH parts AS (
        SELECT u.work_order_id, sum(u.quantity * p.unit_cost) AS cost
        FROM work_order_parts u JOIN spare_parts p USING (part_number) GROUP BY 1
    )
    SELECT {column} AS {name}, count(*) AS work_orders, sum(w.labor_cost) AS labor_cost,
           COALESCE(sum(parts.cost), 0) AS parts_cost,
           sum(w.labor_cost) + COALESCE(sum(parts.cost), 0) AS total_cost
    FROM work_orders w LEFT JOIN parts USING (work_order_id)
    WHERE w.status = 'closed'
      AND w.opened BETWEEN COALESCE(%(start)s::date, '-infinity') AND COALESCE(%(end)s::date, 'infinity')
    GROUP BY 1 ORDER BY {order}
"""

# Agents choose one of these names. They never supply a column.
MAINTENANCE_COSTS = {
    "asset": _COSTS.format(column="w.asset_id", name="asset", order="total_cost DESC, 1"),
    "site": _COSTS.format(column="w.site", name="site", order="total_cost DESC, 1"),
    "type": _COSTS.format(column="w.type", name="type", order="total_cost DESC, 1"),
    "month": _COSTS.format(column="to_char(w.opened, 'YYYY-MM')", name="month", order="1"),
}
