# KMZ Parser

Desktop tool for loading KMZ/KML files, browsing the KML hierarchy (Document, Folder, Placemark), selecting nodes and export columns, and writing placemark data to Excel.

## Setup

```bash
cd kmz_parser
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Run

```bash
python app.py
```

## Usage

1. Enter a file path or click **Browse...** to choose a `.kmz` or `.kml` file.
2. Click **Load** to parse the file and populate the KML structure tree.
3. Double-click the **Include** column to select Documents, Folders, or individual Placemarks for export. Selecting a Folder includes all descendant Placemarks.
4. Check the columns you want in the Excel output (latitude, longitude, name, ExtendedData fields, etc.).
5. Click **Export to Excel...** and choose a save location.

## Export columns

Standard fields:

- `folder_path` — ancestor Document/Folder path
- `name`, `description`
- `latitude`, `longitude`, `altitude` — first coordinate vertex
- `geometry_type` — `point`, `line`, `polygon`, or `none`
- `coordinates` — full coordinate string (`lon,lat,alt; ...`)

ExtendedData keys found in the file appear as additional optional columns after load.

## Notes

- For LineString and Polygon geometries, latitude/longitude/altitude use the first vertex.
- ExtendedData is matched to placemarks by document order in the KML XML.
