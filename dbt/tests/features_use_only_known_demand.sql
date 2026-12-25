-- Rebuilds the two-day lag separately and compares it with the features table.
-- A row here means a feature used a value that was not known at the cutoff.
select f.hour_ist
from {{ ref('features') }} as f
where f.demand_2d_ago is not null
    and not exists (
        select 1
        from {{ ref('demand_versions') }} as v
        where v.hour_ist = f.hour_ist - interval 2 day
            and v.demand_mw = f.demand_2d_ago
            and v.known_from <= f.cutoff_ist
    )
