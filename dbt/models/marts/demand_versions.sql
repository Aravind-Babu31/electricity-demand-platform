-- Every version of every hour (a type 2 history). A row was the current truth from
-- known_from until known_to. known_to is empty for the latest version.
with checked as (
    select
        *,
        demand_mw = lag(demand_mw) over by_load as is_frozen,
        median(demand_mw) over (by_load rows between 2 preceding and 2 following) as nearby_median
    from {{ ref('stg_demand_loads') }}
    window by_load as (partition by load_id order by hour_ist)
)

select
    hour_ist,
    demand_mw,
    source,
    load_id,
    case
        when not is_complete then 'incomplete'
        when demand_mw <= 0 then 'not positive'
        when is_frozen then 'frozen'
        when abs(demand_mw / nearby_median - 1) > {{ var('spike_threshold') }} then 'spike'
    end as quality_issue,
    known_from,
    lead(known_from) over (partition by hour_ist order by known_from) as known_to
from checked
