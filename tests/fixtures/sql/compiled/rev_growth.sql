with paid_orders as (

    select
        date_trunc('month', created_at)::date as revenue_month,
        net_amount
    from "metriccourt"."staging"."stg_orders"
    where status = 'paid'
      and is_test_order = false
      and deleted_at is null
      and refunded_amount = 0

)

select
    revenue_month,
    sum(net_amount) as revenue
from paid_orders
group by revenue_month