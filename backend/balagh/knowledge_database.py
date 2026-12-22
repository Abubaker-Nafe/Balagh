# Shared schema search-path statement for knowledge queries that use PostgreSQL extensions.
from sqlalchemy import text

# Extensions may already be installed in a different schema on a hosted database.
# Limit their search path to this transaction and leave the application schema first.
KNOWLEDGE_SEARCH_PATH = text("""
    SELECT pg_catalog.set_config(
        'search_path',
        pg_catalog.quote_ident(current_schema()) ||
        coalesce(',' || string_agg(DISTINCT pg_catalog.quote_ident(n.nspname), ','), ''),
        true
    )
    FROM pg_catalog.pg_extension AS e
    JOIN pg_catalog.pg_namespace AS n ON n.oid = e.extnamespace
    WHERE e.extname IN ('vector', 'pg_trgm') AND n.nspname <> current_schema()
""")
