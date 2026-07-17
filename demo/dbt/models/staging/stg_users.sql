select
    user_id,
    created_at,
    last_seen_at,
    email,
    is_test_user,
    deleted_at,
    status
from {{ source('raw', 'users') }}
