select
    order_id,
    customer_id,
    created_at,
    paid_at,
    status,
    is_test_order,
    deleted_at,
    gross_amount,
    net_amount,
    refunded_amount
from {{ source('raw', 'orders') }}
