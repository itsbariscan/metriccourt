select o.id, l.doubled from orders as o cross join lateral (select o.amount * 2 as doubled) as l
