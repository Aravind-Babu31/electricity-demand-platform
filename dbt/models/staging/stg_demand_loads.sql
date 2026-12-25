-- One row per hour per saved report, with the time that report became known.
-- An hour's demand is the average of its four 15-minute readings.
with files as (
    select
        file_name,
        day_ist,
        fetched_at_ist,
        row_number() over (partition by day_ist order by fetched_at_ist) as version_number
    from (select distinct file_name, day_ist, fetched_at_ist from {{ source('raw', 'demand_readings') }})
),

hourly as (
    select
        file_name,
        date_trunc('hour', reading_ist) as hour_ist,
        avg(demand_mw) as demand_mw,
        count(demand_mw) as reading_count
    from {{ source('raw', 'demand_readings') }}
    group by all
)

select
    hourly.hour_ist,
    hourly.demand_mw,
    hourly.reading_count = 4 as is_complete,
    'grid_india' as source,
    files.file_name as load_id,
    -- A report downloaded months later was still public at the time. For a first version
    -- fetched more than 3 days late we therefore assume the usual publishing delay.
    case
        when files.version_number = 1
            and files.fetched_at_ist > files.day_ist + interval 4 day
        then files.day_ist + interval 1 day + interval ({{ var('assumed_delay_hours') }}) hour
        else files.fetched_at_ist
    end as known_from
from hourly
inner join files using (file_name)
where hourly.demand_mw is not null

union all

-- The history file fills only the days that have no Grid-India report.
select
    hour_ist,
    demand_mw,
    true as is_complete,
    'history' as source,
    'history' as load_id,
    date_trunc('day', hour_ist) + interval 1 day
        + interval ({{ var('assumed_delay_hours') }}) hour as known_from
from {{ source('raw', 'demand_history') }}
where cast(hour_ist as date) not in (select day_ist from files)
