# NI Archaeology Mapper v0.4.0 (lightweight browser-map build)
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
    QTextBrowser
)



APP_NAME = "NI Archaeology Mapper"
VERSION = "0.4.0"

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



def arcgis_query(url, params):
    p = dict(params)
    p["f"] = "json"
    resp = requests.get(url, params=p, timeout=TIMEOUT, headers={"User-Agent": f"{APP_NAME}/{VERSION}"})
    resp.raise_for_status()
    data = resp.json()
    if data.get("error"):
        raise RuntimeError(data["error"].get("message", str(data["error"])))
    return data



def fetch_arcgis_pages(url, base_params, status_callback=None, source_label="GIS source"):
    collected = []
    offset = 0
    while True:
        params = dict(base_params)
        params.update({"resultOffset": offset, "resultRecordCount": PAGE_SIZE, "orderByFields": "OBJECTID"})
        if status_callback:
            status_callback(f"Downloading {source_label} records (page {offset // PAGE_SIZE + 1})...")
        data = arcgis_query(url, params)
        features = data.get("features", []) or []
        collected.extend(features)
        if not features:
            break
        offset += len(features)
        if not data.get("exceededTransferLimit", False) and len(features) < PAGE_SIZE:
            break
        # Guard against services that ignore offsets / endlessly repeat pages.
        if offset > 100000:
            break
    return collected



def first_value(attrs, *names, default=""):
    for name in names:
        value = attrs.get(name)
        if value not in (None, ""):
            return value
    return default



def feature_xy(feature, attrs):
    geom = feature.get("geometry") or {}
    lat = geom.get("y", first_value(attrs, "Latitude", "LATITUDE", "Lat", default=None))
    lon = geom.get("x", first_value(attrs, "Longitude", "LONGITUDE", "Lon", default=None))
    # ArcGIS point coordinates may use a different field naming convention.
    if lat is None or lon is None:
        return None, None
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None, None
    # If returned geometry is projected rather than geographic, skip it.
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None, None
    return lat, lon



def record_from_feature(feature, source, name, typ, county, description, url):
    attrs = feature.get("attributes") or {}
    lat, lon = feature_xy(feature, attrs)
    if lat is None or lon is None or not is_ni_coordinate(lat, lon):
        return None
    return {
        "name": str(name or "Unnamed archaeological record"),
        "type": str(typ or ""),
        "county": str(county or "Northern Ireland"),
        "source": source,
        "lat": lat,
        "lon": lon,
        "description": str(description or ""),
        "url": str(url or ""),
        "attrs": attrs,
    }



def fetch_excavations(status_callback=None):
    county_sql = ",".join("'" + c.replace("'", "''") + "'" for c in NI_COUNTIES)
    # County values vary in capitalization and occasionally use county-name aliases;
    # spatial filtering is also applied after retrieval.
    features = fetch_arcgis_pages(
        EXCAVATIONS_URL,
        {"where": f"County IN ({county_sql})", "outFields": "*", "returnGeometry": "true", "outSR": 4326},
        status_callback, "Excavations.ie"
    )
    out = []
    for f in features:
        a = f.get("attributes") or {}
        name = first_value(a, "Site_Name", "SiteName", "Name", "NAME", default="Excavation record")
        typ = first_value(a, "Site_Type", "SiteType", "Type", "TYPE")
        county = first_value(a, "County", "COUNTY")
        desc = " | ".join(str(first_value(a, k, default="")) for k in ["Author", "Licence_Number", "SMR_Number", "Description"] if first_value(a, k, default=""))
        url = first_value(a, "URL", "Url", "url", default="https://excavations.ie/")
        r = record_from_feature(f, "Excavations.ie", name, typ, county, desc, url)
        if r:
            out.append(r)
    return out



def fetch_heroni(status_callback=None):
    # Ireland 1995 / Irish Grid bounding box around NI. ArcGIS geometry is JSON.
    bbox = {"xmin": 180000, "ymin": 280000, "xmax": 400000, "ymax": 470000,
            "spatialReference": {"wkid": 29900}}
    features = fetch_arcgis_pages(
        HERONI_URL,
        {"where": "1=1", "geometry": json.dumps(bbox), "geometryType": "esriGeometryEnvelope",
         "spatialRel": "esriSpatialRelIntersects", "inSR": 29900, "outSR": 4326,
         "outFields": "*", "returnGeometry": "true"},
        status_callback, "HERoNI/HED"
    )
    out = []
    for f in features:
        a = f.get("attributes") or {}
        name = first_value(a, "Edited_Type", "General_Type", "SMRNo", "SMR_No", "Name", default="Monument record")
        typ = first_value(a, "Edited_Type", "General_Type", "Type")
        county = first_value(a, "Council", "County", "District")
        desc = " | ".join(str(x) for x in [
            "SMR: " + str(first_value(a, "SMRNo", "SMR_No")),
            "Period: " + str(first_value(a, "General_Period", "Period")),
            "Townland: " + str(first_value(a, "Townland_s_", "Townland", "TownlandName")),
            "Grid reference: " + str(first_value(a, "Grid_Reference", "GridReference")),
        ] if x and not x.endswith(": "))
        url = "https://www.communities-ni.gov.uk/services/historic-environment-map-viewer"
        r = record_from_feature(f, "HERoNI / HED", name, typ, county, desc, url)
        if r:
            out.append(r)
    return out



class SearchWorker(QThread):
    results_ready = Signal(list, dict, str)
    status = Signal(str)



    def __init__(self, query, do_exc, do_hed):
        super().__init__()
        self.query = query
        self.do_exc = do_exc
        self.do_hed = do_hed



    def run(self):
        datasets, errors = [], {}
        if self.do_exc:
            self.status.emit("Querying Excavations.ie GIS...")
            try:
                datasets.extend(fetch_excavations(self.status.emit))
            except Exception as e:
                errors["Excavations.ie"] = str(e)
        if self.do_hed:
            self.status.emit("Querying HERoNI / HED GIS...")
            try:
                datasets.extend(fetch_heroni(self.status.emit))
            except Exception as e:
                errors["HERoNI / HED"] = str(e)
        groups = query_groups(self.query)
        terms = terms_for_query(self.query)
        matches = []
        for r in datasets:
            attrs = r.get("attrs", {})
            # Include human-readable normalized record fields as well as attributes.
            searchable = " ".join([r.get("name", ""), r.get("type", ""), r.get("county", ""), r.get("description", ""),
                                 " ".join(str(v) for v in attrs.values() if v is not None)]).lower()
            if not groups:
                continue
            matched_groups = [[t for t in group if t in searchable] for group in groups]
            if all(matched_groups):
                hits = [t for group_hits in matched_groups for t in group_hits]
                original_all = all(word in searchable for word in self.query.lower().split())
                r["score"] = 100 if original_all else min(90, 35 + len(hits) * 8)
                r["matched_terms"] = list(dict.fromkeys(hits))
                matches.append(r)
        matches.sort(key=lambda r: (-r["score"], r["source"], r["name"]))
        self.results_ready.emit(matches, errors, ", ".join(terms))



class Mapper(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} v{VERSION}")
        self.resize(1450, 900)
        self.results = []
        self.errors = {}
        self.map_path = None
        self.setup()
        self.render_map([])



    def setup(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        heading = QLabel(f"{APP_NAME}  |  Version {VERSION}")
        heading.setStyleSheet("font-size:20px;font-weight:bold;padding:6px")
        root.addWidget(heading)
        searchrow = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search keywords (e.g. Neolithic house, court tomb, lithic scatter)")
        self.search.returnPressed.connect(self.run_search)
        btn = QPushButton("SEARCH")
        btn.clicked.connect(self.run_search)
        searchrow.addWidget(self.search)
        searchrow.addWidget(btn)
        root.addLayout(searchrow)
        sourcerow = QHBoxLayout()
        self.exc = QCheckBox("Excavations.ie")
        self.exc.setChecked(True)
        self.hed = QCheckBox("HERoNI Sites & Monuments")
        self.hed.setChecked(True)
        self.ads = QCheckBox("ADS discovery (web)")
        self.ads.setChecked(False)
        sourcerow.addWidget(self.exc)
        sourcerow.addWidget(self.hed)
        sourcerow.addWidget(self.ads)
        sourcerow.addStretch()
        root.addLayout(sourcerow)
        self.status = QLabel("Ready. Searches GIS sources; ADS opens web discovery only.")
        root.addWidget(self.status)
        split = QSplitter()
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.addWidget(QLabel("Results"))
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self.select)
        lv.addWidget(self.list)
        self.detail = QTextBrowser()
        self.detail.setOpenExternalLinks(True)
        self.detail.setMaximumHeight(180)
        lv.addWidget(self.detail)
        exp = QPushButton("Export results to CSV")
        exp.clicked.connect(self.export)
        lv.addWidget(exp)
        split.addWidget(left)
        map_panel = QWidget()
        map_layout = QVBoxLayout(map_panel)
        map_layout.addWidget(QLabel("Interactive map is generated locally and opened in your default web browser."))
        self.map_status = QLabel("Map will be created after a search.")
        self.map_status.setWordWrap(True)
        map_layout.addWidget(self.map_status)
        self.open_map_btn = QPushButton("OPEN INTERACTIVE MAP")
        self.open_map_btn.setEnabled(False)
        self.open_map_btn.clicked.connect(self.open_map)
        map_layout.addWidget(self.open_map_btn)
        map_layout.addStretch()
        split.addWidget(map_panel)
        split.setSizes([390, 1000])
        root.addWidget(split)



    def run_search(self):
        q = self.search.text().strip()
        if not q:
            QMessageBox.information(self, "Search", "Enter a keyword or phrase.")
            return
        if not self.exc.isChecked() and not self.hed.isChecked() and not self.ads.isChecked():
            QMessageBox.warning(self, "Search", "Select at least one source.")
            return
        self.list.clear()
        self.detail.clear()
        self.results = []
        self.status.setText("Searching selected sources...")
        self.render_map([])
        self.worker = SearchWorker(q, self.exc.isChecked(), self.hed.isChecked())
        self.worker.status.connect(self.status.setText)
        self.worker.results_ready.connect(self.complete)
        self.worker.start()
        if self.ads.isChecked():
            # ADS has separate Data Catalogue, Library and Archives search systems.
            # This is discovery-only; ADS results are not imported into the map.
            ads_url = "https://www.google.com/search?q=" + quote_plus(
                "site:archaeologydataservice.ac.uk " + q + " Northern Ireland archaeology"
            )
            webbrowser.open(ads_url)



    def complete(self, results, errors, expansion_terms):
        self.results = results
        self.errors = errors
        self.list.clear()
        for r in results:
            item = QListWidgetItem(
                f"{r['name']} | {r['county']} | {r['source']} | relevance {r['score']}"
            )
            item.setData(256, r)  # Qt.UserRole (numeric value)
            self.list.addItem(item)
        self.render_map(results)
        msg = f"{len(results)} mapped matches. Search expansion: {expansion_terms or '(none)'}"
        if errors:
            msg += " | Source errors: " + "; ".join(f"{k}: {v[:140]}" for k, v in errors.items())
        self.status.setText(msg)
        if errors and not results:
            QMessageBox.warning(self, "Source errors", "No results returned.\n\n" + "\n".join(f"{k}: {v}" for k, v in errors.items()))



    def select(self, idx):
        if idx < 0 or idx >= self.list.count():
            return
        item = self.list.item(idx)
        r = item.data(256)
        if not r:
            return
        safe = lambda s: html.escape(str(s))
        self.detail.setHtml(
            f"<b>{safe(r['name'])}</b><br>Source: {safe(r['source'])}<br>County: {safe(r['county'])}<br>"
            f"Type: {safe(r['type'])}<br>Coordinates: {r['lat']:.5f}, {r['lon']:.5f}<br>"
            f"Description: {safe(r['description'])}<br>Matched terms: {safe(', '.join(r.get('matched_terms', [])))}<br>"
            f"<a href='{safe(r['url'])}'>Open source</a>"
        )



    def render_map(self, records):
        # Generate a standalone interactive Folium HTML map; no embedded Chromium.
        m = folium.Map(location=[54.65, -6.65], zoom_start=8, tiles="OpenStreetMap", control_scale=True)
        fg1 = folium.FeatureGroup(name="Excavations.ie", show=True)
        fg2 = folium.FeatureGroup(name="HERoNI / HED", show=True)
        for r in records:
            popup = (
                f"<b>{html.escape(r['name'])}</b><br>{html.escape(r['source'])}<br>"
                f"{html.escape(r['county'])}<br>{html.escape(r['type'])}<br>"
                f"{html.escape(r['description'])}<br><a href='{html.escape(r['url'], quote=True)}' target='_blank'>Open source record</a>"
            )
            color = "orange" if r["source"] == "Excavations.ie" else "blue"
            marker = folium.Marker(
                [r["lat"], r["lon"]], tooltip=r["name"],
                popup=folium.Popup(popup, max_width=360),
                icon=folium.Icon(color=color, icon="info-sign")
            )
            marker.add_to(fg1 if r["source"] == "Excavations.ie" else fg2)
        fg1.add_to(m)
        fg2.add_to(m)
        folium.LayerControl(collapsed=False).add_to(m)
        if records:
            m.fit_bounds([[r["lat"], r["lon"]] for r in records], padding=(25, 25))
        else:
            folium.Rectangle(
                bounds=[[54.0, -8.2], [55.45, -5.3]], color="#d97706", fill=False,
                tooltip="Northern Ireland search area"
            ).add_to(m)
        title_html = f'<div style="position:fixed;top:10px;left:50px;z-index:9999;background:white;padding:6px;border:1px solid #999;font:14px sans-serif">NI Archaeology Mapper v{VERSION}</div>'
        m.get_root().html.add_child(folium.Element(title_html))
        self.map_path = os.path.join(tempfile.gettempdir(), "ni_archaeology_map_v040.html")
        m.save(self.map_path)
        self.map_status.setText(f"Map ready: {len(records)} plotted records. Click the button to open the interactive map.")
        self.open_map_btn.setEnabled(True)


    def open_map(self):
        if getattr(self, "map_path", None) and os.path.exists(self.map_path):
            webbrowser.open(QUrl.fromLocalFile(os.path.abspath(self.map_path)).toString())
        else:
            QMessageBox.information(self, "Map", "Run a search first to generate the map.")



    def export(self):
        if not self.results:
            QMessageBox.information(self, "Export", "No results to export.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export CSV", "NI_Archaeology_Results.csv", "CSV (*.csv)")
        if not path:
            return
        cols = ["name", "type", "county", "source", "lat", "lon", "description", "url", "score", "matched_terms"]
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.DictWriter(f, fieldnames=cols)
                w.writeheader()
                for r in self.results:
                    row = {k: r.get(k, "") for k in cols}
                    row["matched_terms"] = "; ".join(r.get("matched_terms", []))
                    w.writerow(row)
            QMessageBox.information(self, "Export", f"Exported {len(self.results)} records.")
        except Exception as e:
            QMessageBox.critical(self, "Export error", str(e))



if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = Mapper()
    win.show()
    sys.exit(app.exec())
