select
    session_id,
    user_id,
    started_at at time zone 'utc' as started_at,
    is_bot,
    is_deleted
from {{ source('raw', 'sessions') }}
