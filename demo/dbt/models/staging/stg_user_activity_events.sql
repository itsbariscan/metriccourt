select
    event_id,
    user_id,
    event_at,
    event_name,
    is_test_event
from {{ source('raw', 'user_activity_events') }}
