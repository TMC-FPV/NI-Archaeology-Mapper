
import sys
import os
import csv
import tempfile
import html
import threading
import requests

import folium

from PySide6.QtCore import QThread, Signal, Qt, QUrl
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLineEdit, QPushButton, QListWidget, QListWidgetItem,
    QLabel, QSplitter, QMessageBox, QCheckBox, QFileDialog
)
from PySide6.QtWebEngineWidgets import QWebEngineView


APP_NAME = "NI Archaeology Mapper"
VERSION = "0.2"

EXCAVATIONS_URL = (
    "https://services-eu1.arcgis.com/v5dOXTEOb7ZHdNyQ/"
    "arcgis/rest/services/Excavationsie/FeatureServer/0/query"
)

HERONI_URL = (
    "https://services2.arcgis.com/BdBkthNLO9mzGAMO/"
    "arcgis/rest/services/Historic_Environment_Division_GIS_Data/"
    "FeatureServer/0/query"
)

NI_COUNTIES = [
    "Antrim", "Armagh", "Down", "Derry",
    "Tyrone", "Fermanagh"
]


# ---------------------------------------------------------
# ARCGIS QUERY HELPERS
# ---------------------------------------------------------

def arcgis_query(url, params):
    params = dict(params)
    params["f"] = "json"

    response = requests.get(
        url,
        params=params,
        timeout=60,
        headers={"User-Agent": "NI-Archaeology-Mapper/0.2"}
    )
    response.raise_for_status()

    data = response.json()

    if "error" in data:
        raise RuntimeError(str(data["error"]))

    return data


def fetch_excavations():

    records = []
    offset = 0
    page_size = 1000

    county_sql = ",".join(f"'{c}'" for c in NI_COUNTIES)
    where = f"County IN ({county_sql})"

    while True:

        data = arcgis_query(
            EXCAVATIONS_URL,
            {
                "where": where,
                "outFields": "*",
                "returnGeometry": True,
                "outSR": 4326,
                "resultOffset": offset,
                "resultRecordCount": page_size,
                "orderByFields": "OBJECTID",
            }
        )

        features = data.get("features", [])
        records.extend(features)

        if not data.get("exceededTransferLimit", False):
            if len(features) < page_size:
                break

        if not features:
            break

        offset += len(features)

    results = []

    for feature in records:

        attrs = feature.get("attributes", {}) or {}
        geometry = feature.get("geometry", {}) or {}

        lat = geometry.get("y", attrs.get("Latitude"))
        lon = geometry.get("x", attrs.get("Longitude"))

        if lat is None or lon is None:
            continue

        results.append({
            "source": "Excavations.ie",
            "name": attrs.get("Site_Name") or "Unnamed excavation",
            "type": attrs.get("Site_Type") or "",
            "county": attrs.get("County") or "",
            "description": " | ".join(
                str(attrs.get(k, "") or "")
                for k in ["Author", "Licence_Number", "SMR_Number"]
            ),
            "url": attrs.get("URL") or "https://excavations.ie/",
            "lat": float(lat),
            "lon": float(lon),
            "attributes": attrs,
        })

    return results


def fetch_heroni():

    records = []
    offset = 0
    page_size = 1000

    # Irish Grid bounding box around Northern Ireland
    bbox = {
        "xmin": 180000,
        "ymin": 280000,
        "xmax": 390000,
        "ymax": 470000,
        "spatialReference": {"wkid": 29900}
    }

    while True:

        data = arcgis_query(
            HERONI_URL,
            {
                "where": "1=1",
                "geometry": str(bbox).replace("'", '"'),
                "geometryType": "esriGeometryEnvelope",
                "spatialRel": "esriSpatialRelIntersects",
                "inSR": 29900,
                "outSR": 4326,
                "outFields": "*",
                "returnGeometry": True,
                "resultOffset": offset,
                "resultRecordCount": page_size,
                "orderByFields": "OBJECTID",
            }
        )

        features = data.get("features", [])
        records.extend(features)

        if not features:
            break

        offset += len(features)

        if not data.get("exceededTransferLimit", False):
            if len(features) < page_size:
                break

    results = []

    for feature in records:

        attrs = feature.get("attributes", {}) or {}
        geometry = feature.get("geometry", {}) or {}

        lat = geometry.get("y")
        lon = geometry.get("x")

        if lat is None or lon is None:
            continue

        results.append({
            "source": "HERoNI / HED",
            "name": (
                attrs.get("Edited_Type")
                or attrs.get("General_Type")
                or attrs.get("SMRNo")
                or "Unnamed monument"
            ),
            "type": attrs.get("Edited_Type") or attrs.get("General_Type") or "",
            "county": attrs.get("Council") or "",
            "description": (
                f"SMR: {attrs.get('SMRNo', '')} | "
                f"Period: {attrs.get('General_Period', '')} | "
                f"Townland: {attrs.get('Townland_s_', '')} | "
                f"Grid reference: {attrs.get('Grid_Reference', '')}"
            ),
            "url": "https://www.communities-ni.gov.uk/services/historic-environment-map-viewer",
            "lat": float(lat),
            "lon": float(lon),
            "attributes": attrs,
        })

    return results


# ---------------------------------------------------------
# SEARCH THREAD - KEEP UI RESPONSIVE
# ---------------------------------------------------------

class SearchWorker(QThread):

    finished_data = Signal(list)
    failed = Signal(str)
    progress = Signal(str)

    def __init__(self, keyword, use_excavations, use_heroni):
        super().__init__()

        self.keyword = keyword
        self.use_excavations = use_excavations
        self.use_heroni = use_heroni

    def run(self):

        all_records = []

        try:

            if self.use_excavations:
                self.progress.emit("Downloading Excavations.ie records...")
                all_records.extend(fetch_excavations())

            if self.use_heroni:
                self.progress.emit("Downloading HERoNI monument records...")
                all_records.extend(fetch_heroni())

            words = [
                w.strip().lower()
                for w in self.keyword.split()
                if w.strip()
            ]

            matches = []

            for record in all_records:

                searchable = " ".join(
                    str(value)
                    for value in record.get("attributes", {}).values()
                    if value is not None
                ).lower()

                # Every entered word must be present.
                if all(word in searchable for word in words):
                    matches.append(record)

            self.finished_data.emit(matches)

        except Exception as e:
            self.failed.emit(str(e))


# ---------------------------------------------------------
# MAIN APPLICATION
# ---------------------------------------------------------

class ArchaeologyMapper(QMainWindow):

    def __init__(self):

        super().__init__()

        self.setWindowTitle(f"{APP_NAME} v{VERSION}")
        self.resize(1450, 900)

        self.results = []
        self.worker = None

        self.setup_ui()
        self.update_map([])

    # -----------------------------------------------------

    def setup_ui(self):

        central = QWidget()
        self.setCentralWidget(central)

        main_layout = QVBoxLayout(central)

        title = QLabel(f"{APP_NAME}  |  Version {VERSION}")
        title.setStyleSheet("font-size: 20px; font-weight: bold;")
        main_layout.addWidget(title)

        # SEARCH ROW

        search_layout = QHBoxLayout()

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText(
            "Keywords e.g. Neolithic house, court tomb, settlement..."
        )
        self.search_box.returnPressed.connect(self.search)

        search_button = QPushButton("SEARCH")
        search_button.clicked.connect(self.search)

        search_layout.addWidget(self.search_box)
        search_layout.addWidget(search_button)

        main_layout.addLayout(search_layout)

        # SOURCE OPTIONS

        source_layout = QHBoxLayout()

        self.excavations_check = QCheckBox("Excavations.ie")
        self.excavations_check.setChecked(True)

        self.heroni_check = QCheckBox("HERoNI Sites & Monuments")
        self.heroni_check.setChecked(True)

        source_layout.addWidget(self.excavations_check)
        source_layout.addWidget(self.heroni_check)
        source_layout.addStretch()

        main_layout.addLayout(source_layout)

        # STATUS

        self.status_label = QLabel(
            "Ready. Search live archaeological GIS datasets."
        )
        main_layout.addWidget(self.status_label)

        # SPLITTER

        splitter = QSplitter(Qt.Horizontal)

        # RESULTS PANEL

        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)

        left_layout.addWidget(QLabel("Search results"))

        self.results_list = QListWidget()
        self.results_list.currentRowChanged.connect(self.select_result)

        left_layout.addWidget(self.results_list)

        self.export_button = QPushButton("Export results to CSV")
        self.export_button.clicked.connect(self.export_csv)

        left_layout.addWidget(self.export_button)

        splitter.addWidget(left_panel)

        # MAP

        self.map_view = QWebEngineView()
        splitter.addWidget(self.map_view)

        splitter.setSizes([370, 1050])

        main_layout.addWidget(splitter)

    # -----------------------------------------------------

    def search(self):

        keyword = self.search_box.text().strip()

        use_excavations = self.excavations_check.isChecked()
        use_heroni = self.heroni_check.isChecked()

        if not use_excavations and not use_heroni:
            QMessageBox.warning(
                self, "Search",
                "Select at least one archaeological source."
            )
            return

        self.results_list.clear()
        self.results = []

        self.status_label.setText("Connecting to live GIS services...")

        self.worker = SearchWorker(
            keyword,
            use_excavations,
            use_heroni
        )

        self.worker.progress.connect(self.update_status)
        self.worker.finished_data.connect(self.search_finished)
        self.worker.failed.connect(self.search_failed)

        self.worker.start()

    # -----------------------------------------------------

    def update_status(self, message):
        self.status_label.setText(message)

    # -----------------------------------------------------

    def search_finished(self, results):

        self.results = results

        self.results_list.clear()

        for record in results:

            label = (
                f'{record["name"]} | '
                f'{record["county"]} | '
                f'{record["source"]}'
            )

            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, record)

            self.results_list.addItem(item)

        self.update_map(results)

        self.status_label.setText(
            f"Search complete: {len(results)} matching records found."
        )

    # -----------------------------------------------------

    def search_failed(self, message):

        self.status_label.setText("Search failed.")

        QMessageBox.warning(
            self,
            "GIS connection error",
            "The search could not be completed.\n\n"
            + message
        )

    # -----------------------------------------------------

    def select_result(self, index):

        if index < 0:
            return

        item = self.results_list.item(index)

        if not item:
            return

        record = item.data(Qt.UserRole)

        self.status_label.setText(
            f'{record["name"]} | {record["source"]}'
        )

    # -----------------------------------------------------

    def update_map(self, results):

        m = folium.Map(
            location=[54.65, -6.65],
            zoom_start=8,
            tiles="OpenStreetMap"
        )

        excavations_group = folium.FeatureGroup(
            name="Excavations.ie",
            show=True
        )

        heroni_group = folium.FeatureGroup(
            name="HERoNI Sites & Monuments",
            show=True
        )

        for record in results:

            safe_name = html.escape(str(record["name"]))
            safe_type = html.escape(str(record["type"]))
            safe_county = html.escape(str(record["county"]))
            safe_source = html.escape(str(record["source"]))
            safe_desc = html.escape(str(record["description"]))
            safe_url = html.escape(str(record["url"]), quote=True)

            popup_html = f"""
            <div style="width:300px">
                <h3>{safe_name}</h3>
                <b>Type:</b> {safe_type}<br>
                <b>County:</b> {safe_county}<br>
                <b>Source:</b> {safe_source}<br><br>
                {safe_desc}<br><br>
                <a href="{safe_url}" target="_blank">
                Open source record / website
                </a>
            </div>
            """

            popup = folium.Popup(
                popup_html,
                max_width=350
            )

            if record["source"] == "Excavations.ie":

                folium.Marker(
                    [record["lat"], record["lon"]],
                    tooltip=safe_name,
                    popup=popup,
                    icon=folium.Icon(color="orange", icon="info-sign")
                ).add_to(excavations_group)

            else:

                folium.Marker(
                    [record["lat"], record["lon"]],
                    tooltip=safe_name,
                    popup=popup,
                    icon=folium.Icon(color="blue", icon="info-sign")
                ).add_to(heroni_group)

        excavations_group.add_to(m)
        heroni_group.add_to(m)

        folium.LayerControl(collapsed=False).add_to(m)

        if results:

            bounds = [
                [r["lat"], r["lon"]]
                for r in results
            ]

            m.fit_bounds(bounds, padding=(30, 30))

        temp_dir = tempfile.gettempdir()
        map_file = os.path.join(
            temp_dir, "ni_archaeology_map.html"
        )

        m.save(map_file)

        self.map_view.load(
            QUrl.fromLocalFile(map_file)
        )

    # -----------------------------------------------------

    def export_csv(self):

        if not self.results:
            QMessageBox.information(
                self, "Export",
                "There are no search results to export."
            )
            return

        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Export archaeological results",
            "NI_Archaeology_Results.csv",
            "CSV Files (*.csv)"
        )

        if not filename:
            return

        fields = [
            "name", "type", "county", "source",
            "lat", "lon", "description", "url"
        ]

        try:

            with open(
                filename, "w",
                newline="", encoding="utf-8-sig"
            ) as f:

                writer = csv.DictWriter(
                    f, fieldnames=fields
                )

                writer.writeheader()

                for record in self.results:

                    writer.writerow({
                        field: record.get(field, "")
                        for field in fields
                    })

            QMessageBox.information(
                self, "Export complete",
                f"Exported {len(self.results)} records."
            )

        except Exception as e:

            QMessageBox.critical(
                self, "Export error", str(e)
            )


# ---------------------------------------------------------
# RUN
# ---------------------------------------------------------

app = QApplication(sys.argv)

window = ArchaeologyMapper()
window.show()

sys.exit(app.exec())
