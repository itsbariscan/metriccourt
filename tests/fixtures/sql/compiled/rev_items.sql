with paid_orders as (

    select
        order_id,
        date_trunc('month', paid_at)::date as revenue_month,
        net_amount
    from "metriccourt"."staging"."stg_orders"
    where status = 'paid'
      and is_test_order = false
      and deleted_at is null
      and refunded_amount = 0

)

select
    o.revenue_month,
    sum(o.net_amount) as revenue
from paid_orders as o
join "metriccourt"."staging"."stg_order_items" as oi
    on o.order_id = oi.order_id
where oi.is_deleted = false
group by o.revenue_month