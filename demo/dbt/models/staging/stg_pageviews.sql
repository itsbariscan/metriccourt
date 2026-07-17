select
    pageview_id,
    session_id,
    user_id,
    viewed_at,
    url
from {{ source('raw', 'pageviews') }}
