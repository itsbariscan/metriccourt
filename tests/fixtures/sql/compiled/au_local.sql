with qualified_sessions as (

    select
        (s.started_at at time zone 'America/New_York')::date as activity_day,
        s.user_id
    from "metriccourt"."staging"."stg_sessions" as s
    join "metriccourt"."staging"."stg_users" as u
        on s.user_id = u.user_id
    where s.is_bot = false
      and s.is_deleted = false
      and u.is_test_user = false
      and u.deleted_at is null
      and u.status = 'active'

)

select
    activity_day,
    count(distinct user_id) as active_users
from qualified_sessions
group by activity_day