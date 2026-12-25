-- Demand cannot be known before its hour is over. Returns the rows that break this.
select hour_ist, known_from
from {{ ref('demand_versions') }}
where known_from < hour_ist + interval 1 hour
