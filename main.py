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
