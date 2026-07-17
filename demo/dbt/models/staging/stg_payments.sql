select
    payment_id,
    order_id,
    paid_at,
    payment_status,
    amount,
    refund_amount
from {{ source('raw', 'payments') }}
