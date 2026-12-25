{# The clean demand N days before the target hour, as it was known when the forecast
   was made (the start of the target day). A later correction is not used. #}
{% macro join_demand_as_known(days) %}
left join {{ ref('demand_versions') }} as d{{ days }}
    on d{{ days }}.hour_ist = hours.hour_ist - interval {{ days }} day
    and d{{ days }}.known_from <= hours.cutoff_ist
    and (d{{ days }}.known_to is null or d{{ days }}.known_to > hours.cutoff_ist)
    and d{{ days }}.quality_issue is null
{% endmacro %}
