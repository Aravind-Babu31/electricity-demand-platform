-- Weather lined up with demand hours, one column per city.
-- Demand for 12:00 IST is the average from 12:00 to 13:00, so its middle is 12:30 IST.
-- That is exactly 07:00 UTC, one of the weather hours, because IST is UTC + 5:30.
with latest as (
    select *
    from {{ source('raw', 'weather') }}
    qualify row_number() over (partition by city, valid_at_utc order by fetched_at_ist desc) = 1
)

select
    valid_at_utc + interval 5 hour as hour_ist,
    {% for city in ['delhi', 'mumbai', 'chennai', 'kolkata', 'guwahati'] %}
    max(temperature_c) filter (city = '{{ city }}') as temperature_{{ city }},
    max(humidity_pct) filter (city = '{{ city }}') as humidity_{{ city }}{{ "," if not loop.last }}
    {% endfor %}
from latest
group by all
