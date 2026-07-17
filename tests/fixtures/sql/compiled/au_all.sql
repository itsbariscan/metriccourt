with all_sessions as (

    select
        (s.started_at at time zone 'utc')::date as activity_day,
        s.user_id
    from "metriccourt"."staging"."stg_sessions" as s
    join "metriccourt"."staging"."stg_users" as u
        on s.user_id = u.user_id

)

select
    activity_day,
    count(distinct user_id) as active_users
from all_sessions
group by activity_day