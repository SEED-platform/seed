"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import datetime as dt
from collections import OrderedDict
from functools import reduce
from operator import or_
from urllib.parse import urlencode

import pint
from django.core.paginator import EmptyPage, Paginator
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils.html import conditional_escape, format_html

from seed.models import Column, PropertyState, TaxLotState
from seed.utils.generic import get_int
from seed.utils.geocode import bounding_box_wkt, long_lat_wkt
from seed.utils.tax_lot_properties import json_response
from seed.utils.ubid import centroid_wkt


def public_feed(org, request, cycles, endpoint="feed"):
    """
    Format all property and taxlot state data to be displayed on a public feed
    """
    base_url = request.build_absolute_uri("/")
    params = request.query_params
    page = get_int(params.get("page"), 1)
    per_page = get_int(params.get("per_page"), 100)
    properties_param = params.get("properties", "true").lower() == "true"
    taxlots_param = params.get("taxlots", "true").lower() == "true"
    if not org.public_feed_labels:
        labels = "Disabled"
    else:
        labels = params.get("labels", None)
        if labels is not None:
            labels = labels.split(",")

    data = {}
    p_count = 0
    t_count = 0
    if properties_param:
        data["properties"], p_count = _add_states_to_data(
            base_url, PropertyState, "propertyview", page, per_page, labels, cycles, org, endpoint
        )

    if taxlots_param:
        data["taxlots"], t_count = _add_states_to_data(base_url, TaxLotState, "taxlotview", page, per_page, labels, cycles, org, endpoint)

    pagination = {
        "page": page,
        "total_pages": int(max(p_count, t_count) / per_page) + 1,
        "per_page": per_page,
    }

    if endpoint == "html":
        organization = {"organization_id": org.id, "organization_name": org.name}
    else:
        organization = {"id": org.id, "name": org.name}

    if properties_param:
        pagination["property_count"] = p_count
    if taxlots_param:
        pagination["taxlot_count"] = t_count

    return {
        "pagination": pagination,
        "query_params": {
            "labels": labels,
            "cycle_ids": cycles if cycles else "all",
            "properties": properties_param,
            "taxlots": taxlots_param,
        },
        "organization": organization,
        "data": data,
    }


def _add_states_to_data(base_url, state_class, view_string, page, per_page, labels, cycles, org, endpoint):
    # Secondary id sort makes feed order stable when multiple states share an
    # identical updated timestamp.
    states = state_class.objects.filter(**{f"{view_string}__cycle__in": cycles, "organization": org}).order_by("-updated", "-id")

    if labels is not None and org.public_feed_labels:
        states = states.filter(**{f"{view_string}__labels__name__in": labels})

    paginator = Paginator(states, per_page)
    try:
        states_paginated = paginator.page(page)
    except EmptyPage:
        states_paginated = paginator.page(paginator.num_pages)

    # Return public and or geojson fields
    base_query = Column.objects.filter(organization_id=org.id, table_name=state_class._meta.object_name)
    # selected public columns are tagged with shared_field_type = 1
    queries = [Q(shared_field_type=1)]
    # if geojson endpoint, include polygon fields
    if endpoint == "geojson":
        polygon_fields = ["bounding_box", "centroid", "property_footprint", "taxlot_footprint", "long_lat"]
        queries.append(Q(column_name__in=polygon_fields))
    # combine queries with 'or'
    queries = reduce(or_, queries)

    public_columns = (
        base_query.filter(queries)
        .annotate(column_name_lower=Lower("column_name"))
        .order_by("column_name_lower")
        .values_list("column_name", "is_extra_data")
    )

    data = []
    for state in states_paginated:
        view = getattr(state, f"{view_string}_set").first()

        state_data = {"id": view.id}

        for name, extra_data in public_columns:
            if name in ["updated", "created"]:
                continue
            if not extra_data:
                value = getattr(state, name, None)
            else:
                value = state.extra_data.get(name, None)
            units = None
            if isinstance(value, pint.Quantity):
                # keep the value unit-less (a plain number); put the units in a sibling
                # "<name>_units" field instead of embedding them in the value itself
                units = str(value.units)
                value = value.magnitude
            if isinstance(value, dt.datetime):
                # convert datetime to readable format
                value = value.strftime("%Y/%m/%d, %H:%M:%S")

            state_data[name] = value
            if units is not None:
                state_data[f"{name}_units"] = units

        json_link = f"{base_url}api/v3/{'properties' if isinstance(state, PropertyState) else 'taxlots'}/{view.id}/?organization_id={view.cycle.organization.id}"
        html_link = f"{base_url}app/#/{'properties' if isinstance(state, PropertyState) else 'taxlots'}/{view.id}"

        # /geo.json
        if endpoint == "geojson":
            state_data["cycle_id"] = view.cycle.id
            state_data["cycle_name"] = view.cycle.name
            state_data["bounding_box"] = bounding_box_wkt(state)
            state_data["long_lat"] = long_lat_wkt(state)
            state_data["centroid"] = centroid_wkt(state)

        # /feed.html
        elif endpoint == "html":
            state_data["cycle"] = f"{view.cycle.name} ({view.cycle.id})"
            state_data["links"] = format_html(
                '<p><a href="{}" target="_blank">JSON</a>, <a href="{}" target="_blank">HTML</a></p>', json_link, html_link
            )

        # /feed.json
        else:
            state_data["cycle"] = {"id": view.cycle.id, "name": view.cycle.name}
            state_data["json_link"] = json_link
            state_data["html_link"] = html_link
        # add labels if enabled
        if org.public_feed_labels:
            state_data["labels"] = ", ".join(view.labels.all().values_list("name", flat=True))
        state_data.update(
            {"updated": state.updated.strftime("%Y/%m/%d, %H:%M:%S"), "created": state.created.strftime("%Y/%m/%d, %H:%M:%S")}
        )

        data.append(state_data)

    return data, len(states)


def get_request_cycles(org, request):
    params = request.query_params
    cycles = params.get("cycles", None)
    if cycles is not None:
        cycles = cycles.split(",")
    else:
        cycles = list(org.cycles.values_list("id", flat=True))
    return cycles


def dict_to_table(data, title, params):
    if not len(data):
        return f"<h2>{title}: None</h2>"
    cnt = 0
    if title == "Properties":
        cnt = params["property_count"]
    else:
        cnt = params["taxlot_count"]
    html = f"<h2>{title}: {cnt}</h2>\n<table>\n"
    # Rows can have different keys, e.g., "<name>_units" only where a quantity has a value
    headers = list(dict.fromkeys(header for datum in data for header in datum))
    # Column names and values are user data, so escape them (`conditional_escape` keeps markup built with `format_html`)
    header_row = "<tr>" + "".join(f"<th>{conditional_escape(header.replace('_', ' ').title())}</th>" for header in headers) + "</tr>\n"
    html += header_row
    for datum in data:
        row = "<tr>" + "".join(f"<td>{conditional_escape(datum.get(header, ''))}</td>" for header in headers) + "</tr>"
        html += row
    html += "</table>"

    return html


def page_navigation_link(base_url, pagination, query_params, next_page):
    page = pagination["page"]
    total_pages = pagination["total_pages"]

    if next_page:
        action_text = "Next"
        query_params["page"] = page + 1 if page < total_pages else total_pages
        condition = page < total_pages
    else:
        action_text = "Previous"
        query_params["page"] = page - 1 if page > 1 else 1
        condition = page > 1

    if condition:
        return f"<a type='button' href='{base_url}?{urlencode(query_params)}'>{action_text}</a>"
    else:
        return ""


# The feed pages only need their inline styles, so block everything else, e.g., scripts if a value were ever left unescaped
PUBLIC_HTML_CSP = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"

PUBLIC_HTML_DISABLED = """
    <html>
        <div style="font-family: 'PT Sans Narrow', 'Helvetica Neue', helvetica, arial, sans-serif;">
            Public feed is not enabled for organization '{}'. Public feed can be enabled in
            <a href="/app/#/accounts/{}" target="_blank">organization settings</a>.
        </div>
    </html>
"""

PUBLIC_HTML_HEADER = """
    <div class="logo_container">
        <a id="logo-link" class="logo" href="/">
        <div class="logo_text">
            <span class="logo_text_seed">Seed</span>
            <span class="logo_text_platform">Platform™</span>
        </div>
        </a>
    </div>
"""

PUBLIC_HTML_STYLE = """
            body {
                font-family: 'PT Sans', 'Helvetica Neue', helvetica, arial, sans-serif;
                font-weight: normal;
                margin: 0;
            }
            #logo-link {
                text-decoration: none;
            }
            .logo_container {
                display: flex;
                height: 50px;
                border-bottom: 1px solid #dcdcdc;

                .logo {
                    display: flex;
                    flex-direction: column;
                    justify-content: center;
                    color: black;

                    .logo_text {
                        padding: 0 20px;
                        font-size: 24px;
                        font-family: 'PT Sans Narrow', 'Helvetica Neue', helvetica, arial, sans-serif;
                        font-weight: normal;
                        text-transform: uppercase;

                        .logo_text_seed {
                        font-family: 'PT Sans', 'Helvetica Neue', helvetica, arial, sans-serif;
                        font-weight: bold;
                        }
                    }
                }
            }

            .page_title {
                display: flex;
                align-items: center;
                justify-content: center;
                overflow: hidden;
                text-overflow: ellipsis;
                padding: 10px 0px;
                border-bottom: 1px solid #dcdcdc;

                h1 {
                    font-size: 18px;
                    font-weight: bold;
                    margin: 0;
                    white-space: nowrap;
                }
            }
            h2 {
                font-size: 18px;
                font-weight: bold;
                margin: 5px 20px 5px 20px;
            }
            .page-num {
                margin: 5px 0px;
            }
            .nav-links {
                margin: 5px; 0px; 5px; 5px;
            }
            .content {
                width: 100vw;
                overflow: scroll;

                .title {
                    margin-left: 20px;
                }
                table, th, td {
                    border: 1px solid #dcdcdc;
                    border-collapse: collapse;
                    padding: 6px 10px 5px;
                    width: 80%;
                }
                table {
                    display: table;
                    border-spacing: 0;
                    margin: 20px;

                    tr:nth-child(odd) {
                        background-color: #eee;
                    }
                }
                tr {
                    display: table-row;
                    background-color: #fff;

                }
                th, td {
                    white-space: nowrap;
                    color: #222;
                    font-size: 13px;
                }

                .table-controls {
                    margin: 20px;
                    display: flex;
                    a {
                        border: 1px solid gray;
                        border-radius: 3px;
                        padding: 5px;
                        margin-right: 5px;
                        text-decoration: none;
                        color: gray;
                    }
                }

            }
        """


def public_geojson(org, cycle, request):
    params = request.query_params
    taxlots_only = params.get("taxlots", "false").lower() == "true"
    feed = public_feed(org, request, [cycle.id], "geojson")
    title = f"Cycle {cycle.id} Public GeoJSON"

    # the inventory can be empty (e.g., a cycle without tax lots) or excluded (`properties=false`)
    data = feed["data"].get("taxlots" if taxlots_only else "properties", [])

    key_mappings = OrderedDict([])
    for key in data[0] if data else []:
        key_mappings.update({key: key})

    geojson = json_response(org.id, title, data, key_mappings)
    return geojson
