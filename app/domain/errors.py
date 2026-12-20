class PaymentNotFound(Exception):
    """Платежа нет или payment_id неверного формата."""


class IdempotencyConflict(Exception):
    """Idempotency-Key уже занят платежом с другими полями."""


class DuplicateIdempotencyKey(Exception):
    """Параллельный запрос с тем же Idempotency-Key успел записать платёж первым."""
