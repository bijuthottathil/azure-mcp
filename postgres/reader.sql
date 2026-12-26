-- The account the gateway uses. Its password comes from the environment when the container starts.
\getenv password POSTGRES_READER_PASSWORD
\if :{?password}
\else
    \warn 'Set POSTGRES_READER_PASSWORD.'
    SELECT 1 / 0;
\endif
CREATE ROLE mcp_reader LOGIN PASSWORD :'password';
ALTER ROLE mcp_reader SET default_transaction_read_only = on;
GRANT SELECT ON work_orders, spare_parts, work_order_parts TO mcp_reader;
