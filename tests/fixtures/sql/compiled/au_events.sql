with product_events as (

    select
        event_at::date as activity_day,
        user_id
    from "metriccourt"."staging"."stg_user_activity_events"
    where is_test_event = false

)

select
    activity_day,
    count(distinct user_id) as active_users
from product_events
group by activity_day