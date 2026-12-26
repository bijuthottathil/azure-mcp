"""Prints the made-up maintenance data as SQL, for the demo PostgreSQL image. See postgres/Dockerfile."""

from datetime import UTC, datetime

from psycopg import sql

from scripts.seed import SCHEMA, make_maintenance


def as_sql() -> str:
    statements = ["BEGIN;", SCHEMA.strip()]
    for table, rows in make_maintenance(datetime.now(UTC).date()).items():
        for row in rows:
            values = sql.SQL(", ").join(sql.Literal(value) for value in row)
            insert = sql.SQL("INSERT INTO {} VALUES ({});").format(sql.Identifier(table), values)
            statements.append(insert.as_string(None))
    return "\n".join([*statements, "COMMIT;"])


if __name__ == "__main__":
    print(as_sql())
