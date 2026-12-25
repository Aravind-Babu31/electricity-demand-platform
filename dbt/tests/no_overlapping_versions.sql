-- For any hour, exactly one version may be current. Returns the hours that break this.
select hour_ist
from {{ ref('demand_versions') }}
group by hour_ist
having count(*) filter (known_to is null) != 1
    or count(*) filter (known_to <= known_from) > 0
