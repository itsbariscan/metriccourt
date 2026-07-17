with qualified_sessions as (

    select
        s.session_id,
        (s.started_at at time zone 'utc')::date as activity_day,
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
    qs.activity_day,
    count(qs.user_id) as active_users
from qualified_sessions as qs
join "metriccourt"."staging"."stg_pageviews" as p
    on qs.session_id = p.session_id
group by qs.activity_day