class SearchWorker(QThread):
    results_ready=Signal(list,dict,str)
    status=Signal(str)
    def __init__(self, query, do_exc, do_hed):
        super().__init__(); self.query=query; self.do_exc=do_exc; self.do_hed=do_hed
    def run(self):
        datasets=[]; errors={}
        if self.do_exc:
            self.status.emit('Querying Excavations.ie GIS...')
            try: datasets.extend(fetch_excavations())
            except Exception as e: errors['Excavations.ie']=str(e)
        if self.do_hed:
            self.status.emit('Querying HERoNI / HED GIS...')
            try: datasets.extend(fetch_heroni())
            except Exception as e: errors['HERoNI / HED']=str(e)
        terms=terms_for_query(self.query)
        groups=query_groups(self.query)
        matches=[]
        for r in datasets:
            attrs=r.get('attrs',{})
            text=' '.join(str(v) for v in attrs.values() if v is not None).lower()
            if not groups:
                continue
            matched_groups=[[t for t in group if t in text] for group in groups]
            if all(group_hits for group_hits in matched_groups):
                hits=[t for group_hits in matched_groups for t in group_hits]
                original_all=all(word in text for word in self.query.lower().split())
                r['score']=100 if original_all else min(90, 35+len(hits)*8)
                r['matched_terms']=hits
                matches.append(r)
        matches.sort(key=lambda r:(-r['score'],r['source'],r['name']))
        self.results_ready.emit(matches,errors,', '.join(terms))

class Mapper(QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle(f'{APP_NAME} v{VERSION}'); self.resize(1400,850)
        self.results=[]; self.errors={}; self.setup(); self.render_map([])
    def setup(self):
        central=QWidget(); self.setCentralWidget(central); root=QVBoxLayout(central)
        heading=QLabel(f'{APP_NAME}  |  Version {VERSION}'); heading.setStyleSheet('font-size:20px;font-weight:bold;padding:6px'); root.addWidget(heading)
        searchrow=QHBoxLayout(); self.search=QLineEdit(); self.search.setPlaceholderText('Search keywords (e.g. Neolithic house, court tomb, lithic scatter)'); self.search.returnPressed.connect(self.run_search)
        btn=QPushButton('SEARCH'); btn.clicked.connect(self.run_search); searchrow.addWidget(self.search); searchrow.addWidget(btn); root.addLayout(searchrow)
        sourcerow=QHBoxLayout(); self.exc=QCheckBox('Excavations.ie'); self.exc.setChecked(True); self.hed=QCheckBox('HERoNI Sites & Monuments'); self.hed.setChecked(True)
        self.ads=QCheckBox('ADS discovery (web)'); self.ads.setChecked(True); sourcerow.addWidget(self.exc); sourcerow.addWidget(self.hed); sourcerow.addWidget(self.ads); sourcerow.addStretch(); root.addLayout(sourcerow)
        self.status=QLabel('Ready. Search live GIS sources. ADS opens a web discovery search, not a direct API connector.'); root.addWidget(self.status)
        split=QSplitter(Qt.Horizontal); left=QWidget(); lv=QVBoxLayout(left)
        lv.addWidget(QLabel('Results')); self.list=QListWidget(); self.list.currentRowChanged.connect(self.select); lv.addWidget(self.list)
        self.detail=QTextBrowser(); self.detail.setMaximumHeight(150); lv.addWidget(self.detail)
        exp=QPushButton('Export results to CSV'); exp.clicked.connect(self.export); lv.addWidget(exp)
        split.addWidget(left); self.map=QWebEngineView(); settings=self.map.settings(); settings.setAttribute(QWebEngineSettings.JavascriptEnabled,True); settings.setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls,True); settings.setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls,True); split.addWidget(self.map); split.setSizes([380,1000]); root.addWidget(split)
    def run_search(self):
        q=self.search.text().strip()
        if not q: QMessageBox.information(self,'Search','Enter a keyword or phrase.'); return
        if not self.exc.isChecked() and not self.hed.isChecked() and not self.ads.isChecked(): QMessageBox.warning(self,'Search','Select at least one source.'); return
        self.list.clear(); self.detail.clear(); self.results=[]; self.status.setText('Searching sources...')
        self.worker=SearchWorker(q,self.exc.isChecked(),self.hed.isChecked()); self.worker.status.connect(self.status.setText); self.worker.results_ready.connect(self.complete); self.worker.start()
        if self.ads.isChecked():
            # ADS maintains distinct Data Catalogue, Library and Archives search interfaces.
            # Use a web discovery query rather than scraping a non-documented API.
            ads_url='https://www.google.com/search?q='+requests.utils.quote('site:archaeologydataservice.ac.uk '+q+' Northern Ireland archaeology')
            webbrowser.open(ads_url)
    def complete(self, results, errors, expansion_terms):
        self.results=results; self.errors=errors; self.list.clear()
        for r in results:
            item=QListWidgetItem(f"{r['name']} | {r['county']} | {r['source']} | relevance {r['score']}"); item.setData(Qt.UserRole,r); self.list.addItem(item)
        self.render_map(results)
        msg=f'{len(results)} mapped matches. Expanded terms: {expansion_terms}'
        if errors: msg+=' | Source errors: '+ '; '.join(f'{k}: {v[:100]}' for k,v in errors.items())
        self.status.setText(msg)
        if errors and not results: QMessageBox.warning(self,'Source errors','No results returned.\n\n'+'\n'.join(f'{k}: {v}' for k,v in errors.items()))
    def select(self,idx):
        if idx<0 or idx>=len(self.results): return
        r=self.results[idx]; safe=lambda s:html.escape(str(s))
        self.detail.setHtml(f"<b>{safe(r['name'])}</b><br>Source: {safe(r['source'])}<br>County: {safe(r['county'])}<br>Type: {safe(r['type'])}<br>Coordinates: {r['lat']:.5f}, {r['lon']:.5f}<br>Description: {safe(r['description'])}<br>Matched terms: {safe(', '.join(r.get('matched_terms',[])))}<br><a href='{safe(r['url'])}'>Open source</a>")
    def render_map(self,records):
        # Use explicit HTML title and robust WebEngine setup. If records exist, fit to them.
        m=folium.Map(location=[54.65,-6.65],zoom_start=8,tiles='OpenStreetMap',control_scale=True)
        fg1=folium.FeatureGroup(name='Excavations.ie',show=True); fg2=folium.FeatureGroup(name='HERoNI / HED',show=True)
        for r in records:
            popup=f"<b>{html.escape(r['name'])}</b><br>{html.escape(r['source'])}<br>{html.escape(r['county'])}<br>{html.escape(r['description'])}<br><a href='{html.escape(r['url'],quote=True)}' target='_blank'>Open source record</a>"
            marker=folium.Marker([r['lat'],r['lon']],tooltip=r['name'],popup=folium.Popup(popup,max_width=330),icon=folium.Icon(color='orange' if r['source']=='Excavations.ie' else 'blue'))
            marker.add_to(fg1 if r['source']=='Excavations.ie' else fg2)
        fg1.add_to(m); fg2.add_to(m); folium.LayerControl(collapsed=False).add_to(m)
        if records: m.fit_bounds([[r['lat'],r['lon']] for r in records],padding=(25,25))
        else: folium.Rectangle(bounds=[[54.0,-8.2],[55.4,-5.3]],color='#d97706',fill=False,tooltip='Northern Ireland extent').add_to(m)
        m.get_root().html.add_child(folium.Element('<div style="position:fixed;top:10px;left:50px;z-index:9999;background:white;padding:6px;border:1px solid #999;font:14px sans-serif">NI Archaeology Mapper v0.3</div>'))
        htmlpath=os.path.join(tempfile.gettempdir(),'ni_archaeology_map_v03.html'); m.save(htmlpath)
        # Load local Folium page with base URL so JS and CSS tile requests work.
        self.map.load(QUrl.fromLocalFile(htmlpath))
    def export(self):
        if not self.results: QMessageBox.information(self,'Export','No results to export.'); return
        path,_=QFileDialog.getSaveFileName(self,'Export CSV','NI_Archaeology_Results.csv','CSV (*.csv)')
        if not path: return
        cols=['name','type','county','source','lat','lon','description','url','score','matched_terms']
        try:
            with open(path,'w',newline='',encoding='utf-8-sig') as f:
                w=csv.DictWriter(f,fieldnames=cols); w.writeheader()
                for r in self.results:
                    row={k:r.get(k,'') for k in cols}; row['matched_terms']='; '.join(r.get('matched_terms',[])); w.writerow(row)
            QMessageBox.information(self,'Export',f'Exported {len(self.results)} records.')
        except Exception as e: QMessageBox.critical(self,'Export error',str(e))

app=QApplication(sys.argv); win=Mapper(); win.show(); sys.exit(app.exec())
