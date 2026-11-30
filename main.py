# NI Archaeology Mapper v0.3.1
# Live archaeological GIS search, Northern Ireland geographic filter, Folium map, CSV export.
# ADS is browser-discovery only (not a direct data/API connector).

import sys
import os
import csv
import html
import tempfile
import webbrowser
import json
import traceback
from urllib.parse import quote_plus

import requests
import folium

from PySide6.QtCore import QThread, Signal, QUrl
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLineEdit, QPushButton, QListWidget, QListWidgetItem,
    QLabel, QSplitter, QMessageBox, QCheckBox, QFileDialog,
    QTextBrowser, QProgressBar
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEngineSettings



APP_NAME = "NI Archaeology Mapper"
VERSION = "0.3.1"

# GIS endpoint URLs carried forward from the prototype. Confirmed service schema
# may vary; the fetch functions tolerate missing fields and report errors.
EXCAVATIONS_URL = (
    "https://services-eu1.arcgis.com/v5dOXTEOb7ZHdNyQ/"
    "arcgis/rest/services/Excavationsie/FeatureServer/0/query"
)
HERONI_URL = (
    "https://services2.arcgis.com/BdBkthNLO9mzGAMO/"
    "arcgis/rest/services/Historic_Environment_Division_GIS_Data/"
    "FeatureServer/0/query"
)


NI_BOUNDS = {"min_lat": 54.00, "max_lat": 55.45, "min_lon": -8.20, "max_lon": -5.30}
NI_COUNTIES = ["Antrim", "Armagh", "Down", "Derry", "Tyrone", "Fermanagh"]
PAGE_SIZE = 1000
TIMEOUT = 60



# ---- Search expansion -------------------------------------------------------
# Groups are ANDed: every group needs at least one hit. Alternatives within a
# group are ORed. Expansion is intentionally conservative to reduce false hits.
EXPANSIONS = {
    "house": ["house", "houses", "dwelling", "dwellings", "building", "buildings", "structure", "structures"],
    "settlement": ["settlement", "settlements", "habitation", "occupation", "domestic"],
    "tomb": ["tomb", "tombs", "burial", "burials", "grave", "graves", "funerary"],
    "court": ["court", "courtyard"],
    "passage": ["passage", "passage tomb", "chambered"],
    "stone": ["stone", "lithic", "flint", "artefact", "artifact"],
    "ringfort": ["ringfort", "ring fort", "rath", "fort"],
    "enclosure": ["enclosure", "enclosed", "enclosing"],
    "cropmark": ["cropmark", "crop mark", "aerial", "aerial photograph"],
    "souterrain": ["souterrain", "underground passage"],
}



def terms_for_query(query):
    terms = []
    for word in query.lower().split():
        terms.extend(EXPANSIONS.get(word, [word]))
    # Keep order, remove duplicates
    return list(dict.fromkeys(terms))



def query_groups(query):
    groups = []
    for word in query.lower().split():
        group = EXPANSIONS.get(word, [word])
        groups.append(list(dict.fromkeys(group)))
    return groups



def is_ni_coordinate(lat, lon):
    try:
        return (NI_BOUNDS["min_lat"] <= float(lat) <= NI_BOUNDS["max_lat"] and
                NI_BOUNDS["min_lon"] <= float(lon) <= NI_BOUNDS["max_lon"])
    except (TypeError, ValueError):
        return False

