# Dedicated analytics connection and query helpers enforce read-only, scoped, time-bounded access.
from contextlib import contextmanager
from time import monotonic

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.sql import Select

# Analytics queries use column grants. The reader has no access to session
# records, report descriptions, citizen IDs, media, or the audit writer.
READ_COLUMNS = {
    "reports": (
        "id", "municipality_id", "category", "department_id", "provisional_department_id",
        "assignee_id", "status", "review_due_at", "resolution_due_at", "created_at",
        "closed_at", "closure_type", "latitude", "longitude",
    ),
    "departments": ("id", "municipality_id", "name"),
    "report_categories": ("municipality_id", "code", "name", "arabic_name"),
    "report_events": ("report_id", "id", "new_status", "created_at"),
    "citizen_feedback": ("report_id", "rating", "comment"),
}
QUERY_SECONDS = 10
CHECK_ROLE = text("""
    SELECT NOT (
        role.rolsuper OR role.rolcreaterole OR role.rolcreatedb OR role.rolreplication
        OR role.rolbypassrls OR has_schema_privilege(current_schema(), 'CREATE')
        OR EXISTS (
            SELECT 1 FROM pg_catalog.pg_auth_members membership WHERE membership.member = role.oid
        )
        OR EXISTS (
            SELECT 1
            FROM pg_catalog.pg_class relation
            JOIN pg_catalog.pg_namespace ns ON ns.oid = relation.relnamespace
            WHERE ns.nspname = current_schema() AND relation.relkind IN ('r', 'p', 'v', 'm', 'f')
            AND (
                has_table_privilege(relation.oid, 'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')
                OR has_any_column_privilege(relation.oid, 'INSERT,UPDATE,REFERENCES')
            )
        )
    )
    FROM pg_catalog.pg_roles role
    WHERE role.rolname = current_user
""")


class AnalyticsUnavailable(Exception):
    pass


# Install the limited SELECT permissions needed by the analytics tools for the configured database role.
def grant_analytics_reads(connection: Connection, *, schema: str, role: str) -> None:
    quote = connection.dialect.identifier_preparer.quote_identifier
    connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA {quote(schema)} TO {quote(role)}")
    for table, columns in READ_COLUMNS.items():
        names = ", ".join(quote(name) for name in columns)
        connection.exec_driver_sql(f"GRANT SELECT ({names}) ON {quote(schema)}.{quote(table)} TO {quote(role)}")


# Expose approved reporting queries with the applicable scope and execution constraints.
class AnalyticsQuery:
    def __init__(self, connection: Connection, deadline: float):
        self._connection = connection
        self._deadline = deadline

    def execute(self, query: Select):
        if not isinstance(query, Select):
            raise TypeError("Analytics tools may execute SELECT statements only.")
        remaining_ms = int((self._deadline - monotonic()) * 1000)
        if remaining_ms <= 0:
            raise AnalyticsUnavailable("The analytics query exceeded its time limit.")
        self._connection.exec_driver_sql(f"SET LOCAL statement_timeout = {remaining_ms}")
        return self._connection.execute(query)


# Open read-only reporting transactions and enforce the configured database limits.
class AnalyticsReader:
    def __init__(self, engine: Engine):
        self.engine = engine

    @contextmanager
    def open(self):
        try:
            with self.engine.begin() as connection:
                connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                connection.exec_driver_sql(f"SET LOCAL statement_timeout = {QUERY_SECONDS * 1000}")
                deadline = monotonic() + QUERY_SECONDS
                if not connection.scalar(CHECK_ROLE):
                    raise AnalyticsUnavailable("Analytics requires a dedicated read-only database role.")
                yield AnalyticsQuery(connection, deadline)
        except DBAPIError as error:
            if getattr(error.orig, "sqlstate", None) == "57014":
                raise AnalyticsUnavailable("The analytics query exceeded its time limit.") from None
            raise AnalyticsUnavailable("The read-only analytics connection could not complete the query.") from None
