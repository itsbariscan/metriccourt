select
    line_item_id,
    order_id,
    product_id,
    quantity,
    unit_price,
    line_amount,
    net_line_amount,
    is_deleted
from {{ source('raw', 'order_items') }}
