with base as (select id, amount from orders) select sum(amount) as total from base
