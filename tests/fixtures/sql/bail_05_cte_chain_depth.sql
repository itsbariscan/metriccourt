with c1 as (select id from orders), c2 as (select id from c1), c3 as (select id from c2), c4 as (select id from c3), c5 as (select id from c4), c6 as (select id from c5) select id from c6
