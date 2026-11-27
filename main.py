
import sys
import csv
import tempfile
import os

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLineEdit, QPushButton, QListWidget, QLabel, QSplitter,
    QMessageBox
)
from PySide6.QtWebEngineWidgets import QWebEngineView

import folium


# ---------------------------------------------------------
# NI ARCHAEOLOGY MAPPER - VERSION 0.1
# ---------------------------------------------------------

APP_NAME = "NI Archaeology Mapper"
VERSION = "0.1"


# DEMO DATA - LIVE DATABASES NOT CONNECTED YET
SITES = [
    {
        "name": "Neolithic settlement - Demo Site 1",
        "type": "Neolithic settlement",
        "county": "Antrim",
        "lat": 54.85,
        "lon": -6.35,
        "source": "Demo data",
        "description": "Example Neolithic settlement record."
    },
    {
        "name": "Neolithic house - Demo Site 2",
        "type": "Neolithic house",
        "county": "Down",
        "lat": 54.40,
        "lon": -5.95,
        "source": "Demo data",
        "description": "Example Neolithic house record."
    },
    {
        "name": "Stone monument - Demo Site 3",
        "type": "Megalithic monument",
        "county": "Derry",
        "lat": 55.00,
        "lon": -7.05,
        "source": "Demo data",
        "description": "Example monument record."
    },
    {
        "name": "Neolithic occupation - Demo Site 4",
        "type": "Neolithic occupation",
        "county": "Armagh",
        "lat": 54.35,
        "lon": -6.65,
        "source": "Demo data",
        "description": "Example occupation record."
    },
    {
        "name": "Neolithic structure - Demo Site 5",
        "type": "Neolithic structure",
        "county": "Tyrone",
        "lat": 54.65,
        "lon": -7.15,
        "source": "Demo data",
        "description": "Example structure record."
    },
    {
        "name": "Prehistoric settlement - Demo Site 6",
        "type": "Settlement",
        "county": "Fermanagh",
        "lat": 54.35,
        "lon": -7.75,
        "source": "Demo data",
        "description": "Example prehistoric settlement record."
    },
]


class ArchaeologyMapper(QMainWindow):

    def __init__(self):
        super().__init__()

        self.setWindowTitle(f"{APP_NAME} v{VERSION}")
        self.resize(1250, 800)

        self.filtered_sites = SITES.copy()

        self.setup_ui()
        self.update_map(self.filtered_sites)
        self.populate_results(self.filtered_sites)

    # -----------------------------------------------------

    def setup_ui(self):

        central = QWidget()
        self.setCentralWidget(central)

        main_layout = QVBoxLayout(central)

        # SEARCH BAR
        search_layout = QHBoxLayout()

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText(
            "Search archaeology keywords (e.g. Neolithic house)"
        )
        self.search_box.returnPressed.connect(self.search)

        search_button = QPushButton("SEARCH")
        search_button.clicked.connect(self.search)

        search_layout.addWidget(self.search_box)
        search_layout.addWidget(search_button)

        main_layout.addLayout(search_layout)

        # STATUS
        self.status_label = QLabel(
            "Demo mode - live archaeological databases not connected"
        )
        main_layout.addWidget(self.status_label)

        # SPLIT VIEW
        splitter = QSplitter()

        # RESULTS PANEL
        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)

        left_layout.addWidget(QLabel("Search results"))

        self.results_list = QListWidget()
        self.results_list.currentRowChanged.connect(self.select_result)

        left_layout.addWidget(self.results_list)

        export_button = QPushButton("Export results to CSV")
        export_button.clicked.connect(self.export_csv)

        left_layout.addWidget(export_button)

        splitter.addWidget(left_panel)

        # MAP PANEL
        self.map_view = QWebEngineView()
        splitter.addWidget(self.map_view)

        splitter.setSizes([300, 950])

        main_layout.addWidget(splitter)

    # -----------------------------------------------------

    def search(self):

        keyword = self.search_box.text().strip().lower()

        if not keyword:
            self.filtered_sites = SITES.copy()
        else:
            self.filtered_sites = [
                site for site in SITES
                if keyword in site["name"].lower()
                or keyword in site["type"].lower()
                or keyword in site["county"].lower()
                or keyword in site["description"].lower()
            ]

        self.populate_results(self.filtered_sites)
        self.update_map(self.filtered_sites)

        self.status_label.setText(
            f"{len(self.filtered_sites)} results | DEMO DATA ONLY"
        )

    # -----------------------------------------------------

    def populate_results(self, sites):

        self.results_list.clear()

        for site in sites:
            label = f'{site["name"]} ({site["county"]})'
            self.results_list.addItem(label)

    # -----------------------------------------------------

    def select_result(self, index):

        if index < 0 or index >= len(self.filtered_sites):
            return

        site = self.filtered_sites[index]

        self.status_label.setText(
            f'{site["name"]} | {site["county"]} | {site["source"]}'
        )

    # -----------------------------------------------------

    def update_map(self, sites):

        # Centre map over Northern Ireland
        m = folium.Map(
            location=[54.65, -6.65],
            zoom_start=8,
            tiles="OpenStreetMap"
        )

        marker_group = folium.FeatureGroup(
            name="Archaeological sites"
        )

        for site in sites:

            popup_html = f"""
            <b>{site['name']}</b><br>
            Type: {site['type']}<br>
            County: {site['county']}<br>
            Source: {site['source']}<br><br>
            {site['description']}
            """

            folium.Marker(
                location=[site["lat"], site["lon"]],
                tooltip=site["name"],
                popup=folium.Popup(popup_html, max_width=300),
                icon=folium.Icon(
                    color="orange",
                    icon="info-sign"
                )
            ).add_to(marker_group)

        marker_group.add_to(m)

        folium.LayerControl().add_to(m)

        # Save temporary HTML map
        temp_dir = tempfile.gettempdir()
        map_file = os.path.join(temp_dir, "ni_archaeology_map.html")

        m.save(map_file)

        self.map_view.load(QUrl.fromLocalFile(map_file))

    # -----------------------------------------------------

    def export_csv(self):

        if not self.filtered_sites:
            QMessageBox.information(
                self, "Export",
                "There are no results to export."
            )
            return

        filename = os.path.join(
            os.path.expanduser("~"),
            "Desktop",
            "NI_Archaeology_Results.csv"
        )

        try:
            with open(filename, "w", newline="", encoding="utf-8-sig") as f:

                writer = csv.DictWriter(
                    f,
                    fieldnames=[
                        "name", "type", "county",
                        "lat", "lon", "source", "description"
                    ]
                )

                writer.writeheader()
                writer.writerows(self.filtered_sites)

            QMessageBox.information(
                self,
                "Export complete",
                f"CSV exported to Desktop:\n{filename}"
            )

        except Exception as e:

            QMessageBox.critical(
                self, "Export error",
                str(e)
            )


# ---------------------------------------------------------
# RUN APPLICATION
# ---------------------------------------------------------

from PySide6.QtCore import QUrl

app = QApplication(sys.argv)
window = ArchaeologyMapper()
window.show()

sys.exit(app.exec())
