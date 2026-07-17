with settled_payments as (

    select
        date_trunc('month', paid_at)::date as revenue_month,
        amount
    from "metriccourt"."staging"."stg_payments"
    where payment_status = 'paid'
      and refund_amount = 0

)

select
    revenue_month,
    sum(amount) as revenue
from settled_payments
group by revenue_month