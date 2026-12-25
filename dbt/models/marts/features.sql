-- One row per hour to forecast. Everything here was known at cutoff_ist, which is the
-- start of the target day. Yesterday's demand is not used, because its report is
-- published only after yesterday ends. The newest usable day is two days back.
{% set lags = [2, 3, 7, 8, 9, 14] %}

with days as (
    select unnest(generate_series(
        (select min(cast(hour_ist as date)) from {{ ref('demand_versions') }}),
        greatest(
            (select max(cast(hour_ist as date)) + 2 from {{ ref('demand_versions') }}),
            cast(now() at time zone 'Asia/Kolkata' as date) + 1
        ),
        interval 1 day
    )) as day_start
),

hours as (
    select
        day_start + to_hours(n) as hour_ist,
        day_start as cutoff_ist,
        n as hour_of_day
    from days
    cross join range(24) as numbers(n)
),

lagged as (
    select
        hours.*,
        {% for days in lags %}
        d{{ days }}.demand_mw as demand_{{ days }}d_ago{{ "," if not loop.last }}
        {% endfor %}
    from hours
    {% for days in lags %}
    {{ join_demand_as_known(days) }}
    {% endfor %}
),

calendar as (select distinct day_ist from {{ source('raw', 'holidays') }})

select
    lagged.*,
    {% for days in [2, 7, 9] %}
    -- A mean of only a few hours would mislead, so it needs at least 20 of the 24.
    case when count(demand_{{ days }}d_ago) over (partition by cutoff_ist) >= 20
        then avg(demand_{{ days }}d_ago) over (partition by cutoff_ist)
    end as day_mean_{{ days }}d_ago,
    {% endfor %}
    isodow(hour_ist) as day_of_week,
    {% for days in [0, 2, 7] %}
    cast(cast(hour_ist as date) - {{ days }} in (select day_ist from calendar) as integer)
        as is_holiday_{{ days }}d_ago,
    {% endfor %}
    weather.* exclude (hour_ist)
from lagged
left join {{ ref('weather_hourly') }} as weather using (hour_ist)
