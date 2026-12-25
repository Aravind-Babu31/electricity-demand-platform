-- One row per hour from the first to the last day with data, using the latest version.
-- Hours without data are kept and marked "missing", so that gaps are visible.
with hours as (
    select unnest(generate_series(
        date_trunc('day', min(hour_ist)),
        date_trunc('day', max(hour_ist)) + interval 23 hour,
        interval 1 hour
    )) as hour_ist
    from {{ ref('demand_versions') }}
)

select
    hours.hour_ist,
    latest.demand_mw,
    latest.source,
    case when latest.hour_ist is null then 'missing' else latest.quality_issue end as quality_issue,
    -- The value to use in calculations: empty if the reading cannot be trusted.
    case when latest.quality_issue is null then latest.demand_mw end as clean_demand_mw
from hours
left join {{ ref('demand_versions') }} as latest
    on latest.hour_ist = hours.hour_ist and latest.known_to is null
