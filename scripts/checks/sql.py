"""SQL проверок, отдельно от кода проверок."""

SERVER_VERSION = "SHOW server_version"
PUBLIC_TABLES_COUNT = "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'"

PUBLIC_TABLES = "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"

ALEMBIC_VERSION = "SELECT version_num FROM alembic_version"

COLUMNS = """
SELECT column_name, data_type, character_maximum_length, numeric_precision, numeric_scale,
       is_nullable, column_default
FROM information_schema.columns
WHERE table_schema = 'public' AND table_name = $1
ORDER BY ordinal_position
"""

INDEXES = """
SELECT indexname, indexdef
FROM pg_indexes
WHERE schemaname = 'public' AND tablename = $1
ORDER BY indexname
"""

INSERT_PAYMENT = """
INSERT INTO payments (id, amount, currency, description, status, idempotency_key, webhook_url)
VALUES (gen_random_uuid(), $1, $2, 'schema check', $3, $4, 'http://example.invalid/webhook')
"""

INSERT_OUTBOX = """
INSERT INTO outbox (id, aggregate_id, event_type, payload)
VALUES (gen_random_uuid(), gen_random_uuid(), 'payment.created', '{}'::jsonb)
RETURNING created_at, published_at
"""

CONSTRAINTS = """
SELECT conname, pg_get_constraintdef(oid)
FROM pg_constraint
WHERE conrelid = ('public.' || $1)::regclass
ORDER BY conname
"""

OUTBOX_STATS = """
SELECT count(*) AS total,
       count(*) FILTER (WHERE published_at IS NOT NULL) AS published,
       count(*) FILTER (WHERE published_at IS NULL) AS pending,
       min(extract(epoch FROM published_at - created_at)) AS delay_min,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM published_at - created_at)) AS delay_p50,
       max(extract(epoch FROM published_at - created_at)) AS delay_max
FROM outbox
"""

PAYMENT_STATS = """
SELECT status, count(*) AS payments,
       count(*) FILTER (WHERE webhook_sent_at IS NOT NULL) AS webhook_sent,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM processed_at - created_at)) AS processing_p50,
       max(extract(epoch FROM processed_at - created_at)) AS processing_max
FROM payments
GROUP BY status
ORDER BY status
"""
