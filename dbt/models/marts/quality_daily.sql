-- The data quality report: one row for each day that has a problem.
select
    cast(hour_ist as date) as day_ist,
    quality_issue,
    count(*) as hours,
    min(hour_ist) as first_hour_ist
from {{ ref('demand_hourly') }}
where quality_issue is not null
group by all
