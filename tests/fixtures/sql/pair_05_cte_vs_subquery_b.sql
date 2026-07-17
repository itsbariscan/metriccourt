select sum(amount) as total from (select id, amount from orders) as x
