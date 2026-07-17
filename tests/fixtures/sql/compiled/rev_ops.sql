with settled_orders as (

    select
        date_trunc('month', paid_at)::date as revenue_month,
        net_amount
    from "metriccourt"."staging"."stg_orders"
    where status in ('paid', 'refunded')
      and deleted_at is null

)

select
    revenue_month,
    sum(net_amount) as revenue
from settled_orders
group by revenue_month