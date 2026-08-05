"""Grazioso Salvare dashboard.

Shows the shelter animals in a table, a breed breakdown chart and a map, with
radio buttons to filter down to each rescue training category.

Run:  python dashboard.py
"""

import dash
from dash import dcc, html, dash_table
from dash.dependencies import Input, Output
import dash_leaflet as dl
import pandas as pd
import plotly.express as px

from animal_shelter import AnimalShelter


# Rescue training categories from the Grazioso Salvare requirements.
WATER_BREEDS = ["Labrador Retriever Mix", "Chesapeake Bay Retriever", "Newfoundland"]
MOUNTAIN_BREEDS = ["German Shepherd", "Alaskan Malamute", "Old English Sheepdog",
                   "Siberian Husky", "Rottweiler"]
DISASTER_BREEDS = ["Doberman Pinscher", "German Shepherd", "Golden Retriever",
                   "Bloodhound", "Rottweiler"]

TABLE_COLUMNS = ["animal_id", "name", "animal_type", "breed", "color",
                 "sex_upon_outcome", "age_upon_outcome", "age_upon_outcome_in_weeks",
                 "outcome_type", "location_lat", "location_long"]

shelter = AnimalShelter()

app = dash.Dash(__name__)

app.layout = html.Div([
    html.Center(html.B(html.H1("Grazioso Salvare Rescue Dog Dashboard"))),
    html.Center(html.P("Christopher Harris - CS 340 Client/Server Development")),
    html.Hr(),

    dcc.RadioItems(
        id="filter-type",
        options=[
            {"label": "Water Rescue", "value": "water"},
            {"label": "Mountain or Wilderness Rescue", "value": "mountain"},
            {"label": "Disaster or Individual Tracking", "value": "disaster"},
            {"label": "Reset", "value": "reset"},
        ],
        value="reset",
        labelStyle={"display": "inline-block", "margin-right": "20px"},
    ),
    html.Hr(),

    dash_table.DataTable(
        id="datatable-id",
        columns=[{"name": c, "id": c} for c in TABLE_COLUMNS],
        data=[],
        page_size=10,
        sort_action="native",
        row_selectable="single",
        selected_rows=[0],
        style_table={"overflowX": "auto"},
    ),
    html.Hr(),

    html.Div(className="row", style={"display": "flex"}, children=[
        html.Div(id="graph-id", className="col s12 m6", style={"width": "50%"}),
        html.Div(id="map-id", className="col s12 m6", style={"width": "50%"}),
    ]),
])


def get_records(filter_type):
    """Pull the animals out of the database and filter them here in Python."""
    records = shelter.read({})

    if filter_type == "water":
        results = []
        for r in records:
            if (r["animal_type"] == "Dog"
                    and r["breed"] in WATER_BREEDS
                    and r["sex_upon_outcome"] == "Intact Female"
                    and 26.0 <= r["age_upon_outcome_in_weeks"] <= 156.0):
                results.append(r)
        return results

    if filter_type == "mountain":
        results = []
        for r in records:
            if (r["animal_type"] == "Dog"
                    and r["breed"] in MOUNTAIN_BREEDS
                    and r["sex_upon_outcome"] == "Intact Male"
                    and 26.0 <= r["age_upon_outcome_in_weeks"] <= 156.0):
                results.append(r)
        return results

    if filter_type == "disaster":
        results = []
        for r in records:
            if (r["animal_type"] == "Dog"
                    and r["breed"] in DISASTER_BREEDS
                    and r["sex_upon_outcome"] == "Intact Male"
                    and 20.0 <= r["age_upon_outcome_in_weeks"] <= 300.0):
                results.append(r)
        return results

    return records


@app.callback(Output("datatable-id", "data"), [Input("filter-type", "value")])
def update_table(filter_type):
    records = get_records(filter_type)
    df = pd.DataFrame.from_records(records)
    if df.empty:
        return []
    return df.to_dict("records")


@app.callback(Output("graph-id", "children"), [Input("datatable-id", "data")])
def update_graph(rows):
    """Count the breeds with pandas and draw a pie chart."""
    if not rows:
        return [html.P("No animals match this filter.")]

    df = pd.DataFrame.from_records(rows)
    counts = df["breed"].value_counts().reset_index()
    counts.columns = ["breed", "count"]

    fig = px.pie(counts, names="breed", values="count", title="Breed Breakdown")
    return [dcc.Graph(figure=fig)]


@app.callback(
    Output("map-id", "children"),
    [Input("datatable-id", "data"), Input("datatable-id", "selected_rows")],
)
def update_map(rows, selected_rows):
    if not rows:
        return [html.P("Nothing to show on the map.")]

    if not selected_rows:
        index = 0
    else:
        index = selected_rows[0]

    if index >= len(rows):
        index = 0

    animal = rows[index]
    lat = animal["location_lat"]
    lon = animal["location_long"]

    return [
        dl.Map(style={"width": "100%", "height": "500px"},
               center=[lat, lon], zoom=10, children=[
            dl.TileLayer(id="base-layer-id"),
            dl.Marker(position=[lat, lon], children=[
                dl.Tooltip(animal["breed"]),
                dl.Popup([html.H1("Animal Name"), html.P(animal["name"])]),
            ]),
        ])
    ]


if __name__ == "__main__":
    app.run_server(debug=True)
