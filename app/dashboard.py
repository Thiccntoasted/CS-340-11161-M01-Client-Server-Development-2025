"""Grazioso Salvare dashboard.

This module is presentation only. It imports nothing from pymongo and builds no
query documents of its own -- it asks AnimalShelter for what it needs and renders
the answer. In the baseline the rescue-category breed lists and the filtering
logic lived here, which meant the UI had to change whenever the data rules did.

Run:  python -m app.dashboard
"""

import logging
import os

import dash
import dash_leaflet as dl
import plotly.express as px
from dash import Input, Output, State, dash_table, dcc, html

from grazioso import AnimalShelter
from grazioso.errors import GraziosoError, RepositoryError, ValidationError
from grazioso.queries import RESCUE_CATEGORIES, RESET_KEY

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("grazioso.dashboard")

TABLE_COLUMNS = [
    ("animal_id", "ID"),
    ("name", "Name"),
    ("animal_type", "Type"),
    ("breed", "Breed"),
    ("color", "Color"),
    ("sex_upon_outcome", "Sex"),
    ("age_upon_outcome", "Age"),
    ("age_upon_outcome_in_weeks", "Age (weeks)"),
    ("outcome_type", "Outcome"),
]

DEFAULT_CENTER = [30.42, -97.74]  # Austin, Texas

# One shelter for the process. It holds the pooled client, so building a new one
# per callback would defeat the pooling.
shelter = AnimalShelter()


def filter_options():
    """Radio options built from the category definitions, not hardcoded here."""
    options = [{"label": c.label, "value": key}
               for key, c in RESCUE_CATEGORIES.items()]
    options.append({"label": "Reset", "value": RESET_KEY})
    return options


app = dash.Dash(__name__, title="Grazioso Salvare Dashboard")

app.layout = html.Div(style={"fontFamily": "Segoe UI, Arial, sans-serif",
                             "margin": "0 auto", "maxWidth": "1400px",
                             "padding": "16px"}, children=[
    html.Center([
        html.H1("Grazioso Salvare Rescue Dog Dashboard"),
        html.P("Christopher Harris - CS 340 Client/Server Development"),
    ]),
    html.Hr(),

    html.Div(style={"display": "flex", "gap": "24px", "alignItems": "center",
                    "flexWrap": "wrap"}, children=[
        html.Div([
            html.Label("Rescue training category", style={"fontWeight": "bold"}),
            dcc.RadioItems(
                id="filter-type",
                options=filter_options(),
                value=RESET_KEY,
                labelStyle={"display": "inline-block", "marginRight": "18px"},
            ),
        ]),
        html.Div([
            html.Label("Search by name", style={"fontWeight": "bold"}),
            html.Br(),
            dcc.Input(id="name-search", type="text", debounce=True,
                      placeholder="e.g. Marina", style={"width": "220px"}),
        ]),
    ]),

    html.Div(id="error-banner", style={"color": "#a00", "margin": "10px 0"}),
    html.Div(id="summary-cards", style={"display": "flex", "gap": "12px",
                                        "flexWrap": "wrap", "margin": "16px 0"}),
    html.Hr(),

    dash_table.DataTable(
        id="datatable-id",
        columns=[{"name": label, "id": field} for field, label in TABLE_COLUMNS],
        data=[],
        page_size=10,
        sort_action="native",
        filter_action="native",
        row_selectable="single",
        selected_rows=[0],
        style_table={"overflowX": "auto"},
        style_cell={"textAlign": "left", "padding": "6px",
                    "fontFamily": "Segoe UI, Arial, sans-serif"},
        style_header={"fontWeight": "bold", "backgroundColor": "#f2f2f2"},
    ),
    html.Hr(),

    html.Div(style={"display": "flex", "flexWrap": "wrap", "gap": "16px"}, children=[
        html.Div(id="breed-chart", style={"flex": "1 1 420px", "minWidth": "360px"}),
        html.Div(id="outcome-chart", style={"flex": "1 1 420px", "minWidth": "360px"}),
        html.Div(id="map-id", style={"flex": "1 1 420px", "minWidth": "360px"}),
    ]),

    # Holds the currently selected category so several callbacks can share it
    # without each one re-reading the radio buttons.
    dcc.Store(id="active-filter",
              data={"category": RESET_KEY, "search": None, "mode": "text"}),
])


def _card(label, value):
    return html.Div(style={
        "border": "1px solid #ddd", "borderRadius": "6px", "padding": "10px 16px",
        "minWidth": "150px", "backgroundColor": "#fafafa",
    }, children=[
        html.Div(label, style={"fontSize": "12px", "color": "#666"}),
        html.Div(str(value), style={"fontSize": "22px", "fontWeight": "bold"}),
    ])


@app.callback(
    Output("active-filter", "data"),
    Output("error-banner", "children"),
    Input("filter-type", "value"),
    Input("name-search", "value"),
)
def update_active_filter(category, search):
    """Validate the selection once so the other callbacks can trust it.

    The rules live in the data layer; this only reports what it says.
    """
    try:
        return shelter.validate_selection(category, search), ""
    except ValidationError as exc:
        log.warning("rejected selection: %s", exc)
        return dash.no_update, "That selection is not valid: %s" % exc
    except RepositoryError as exc:
        log.error("database unavailable: %s", exc)
        return dash.no_update, "Database error: %s" % exc


@app.callback(
    Output("datatable-id", "data"),
    Output("datatable-id", "selected_rows"),
    Input("active-filter", "data"),
)
def update_table(active):
    try:
        rows = shelter.find_rescue_candidates(
            category_key=active["category"], search=active["search"],
            search_mode=active["mode"],
        )
    except GraziosoError as exc:
        log.warning("table query rejected: %s", exc)
        return [], []
    return rows, ([0] if rows else [])


@app.callback(Output("summary-cards", "children"), Input("active-filter", "data"))
def update_summary(active):
    """The analytics view, computed entirely by MongoDB in one round trip."""
    try:
        summary = shelter.summary(
            category_key=active["category"], search=active["search"],
            search_mode=active["mode"],
        )
    except GraziosoError as exc:
        log.warning("summary rejected: %s", exc)
        return [html.Div("Summary unavailable: %s" % exc)]

    return [
        _card("Animals", summary["total_animals"]),
        _card("Distinct breeds", summary["distinct_breeds"]),
        _card("Average age (weeks)", summary["average_age_weeks"]),
        _card("Youngest (weeks)", summary["youngest_weeks"]),
        _card("Oldest (weeks)", summary["oldest_weeks"]),
    ]


@app.callback(Output("breed-chart", "children"), Input("active-filter", "data"))
def update_breed_chart(active):
    """Breed counts come back already grouped; nothing is counted in Python."""
    try:
        counts = shelter.breed_counts(
            category_key=active["category"], search=active["search"],
            search_mode=active["mode"], top=12,
        )
    except GraziosoError as exc:
        return [html.P("Breed chart unavailable: %s" % exc)]

    if not counts:
        return [html.P("No animals match this filter.")]

    figure = px.pie(
        names=[row["breed"] for row in counts],
        values=[row["count"] for row in counts],
        title="Breed breakdown",
    )
    figure.update_traces(textposition="inside", textinfo="percent")
    return [dcc.Graph(figure=figure)]


@app.callback(Output("outcome-chart", "children"), Input("active-filter", "data"))
def update_outcome_chart(active):
    try:
        counts = shelter.outcome_counts(
            category_key=active["category"], search=active["search"],
            search_mode=active["mode"],
        )
    except GraziosoError as exc:
        return [html.P("Outcome chart unavailable: %s" % exc)]

    if not counts:
        return [html.P("No outcomes to summarise.")]

    figure = px.bar(
        x=[row["outcome_type"] for row in counts],
        y=[row["count"] for row in counts],
        labels={"x": "Outcome", "y": "Animals"},
        title="Outcomes",
        text=["%s%%" % row["percent"] for row in counts],
    )
    return [dcc.Graph(figure=figure)]


@app.callback(
    Output("map-id", "children"),
    Input("active-filter", "data"),
    Input("datatable-id", "selected_rows"),
    State("datatable-id", "data"),
)
def update_map(active, selected_rows, rows):
    """Markers for the whole filtered set, with the selected animal highlighted."""
    try:
        points = shelter.map_points(
            category_key=active["category"], search=active["search"],
            search_mode=active["mode"], limit=250,
        )
    except GraziosoError as exc:
        return [html.P("Map unavailable: %s" % exc)]

    if not points:
        return [html.P("Nothing to show on the map.")]

    selected_id = None
    if rows and selected_rows:
        index = selected_rows[0]
        if 0 <= index < len(rows):
            selected_id = rows[index].get("animal_id")

    center = DEFAULT_CENTER
    markers = []
    for point in points:
        position = [point["location_lat"], point["location_long"]]
        is_selected = point["animal_id"] == selected_id
        if is_selected:
            center = position
        markers.append(dl.Marker(position=position, children=[
            dl.Tooltip("%s - %s" % (point["name"], point["breed"])),
            dl.Popup([
                html.H4(point["name"]),
                html.P(point["breed"]),
                html.P("Outcome: %s" % (point.get("outcome_type") or "Unknown")),
            ]),
        ]))

    return [dl.Map(style={"width": "100%", "height": "460px"},
                   center=center, zoom=10 if selected_id else 9,
                   children=[dl.TileLayer(), dl.LayerGroup(markers)])]


def main():
    host = os.environ.get("DASH_HOST", "127.0.0.1")
    port = int(os.environ.get("DASH_PORT", "8050"))
    debug = os.environ.get("DASH_DEBUG", "").lower() in ("1", "true", "yes")

    log.info("Connected to %s", shelter.settings.describe())
    log.info("Serving on http://%s:%d/", host, port)
    app.run(host=host, port=port, debug=debug)


if __name__ == "__main__":
    main()
