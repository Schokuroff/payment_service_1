"""SQL вкладки «Админ» демо-страницы: только чтение. Отдельно от логики, как в scripts/checks/sql.py."""

from sqlalchemy import text

PAYMENTS_BY_STATUS = text("SELECT status, count(*) AS count FROM payments GROUP BY status ORDER BY status")

WEBHOOK_PENDING = text("SELECT count(*) FROM payments WHERE status <> 'pending' AND webhook_sent_at IS NULL")

OUTBOX_UNPUBLISHED = text("SELECT count(*) FROM outbox WHERE published_at IS NULL")

LATEST_PAYMENTS = text(
    """
    SELECT id, amount, currency, description, status, idempotency_key,
           failure_reason, created_at, processed_at, webhook_sent_at
    FROM payments
    ORDER BY created_at DESC
    LIMIT :limit
    """
)
