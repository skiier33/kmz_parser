"""Parse KMZ/KML files into a hierarchy tree and export-ready placemark records."""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import PurePosixPath
from typing import Literal, Optional

from fastkml import Document, Folder, KML, Placemark
from fastkml.geometry import LineString, MultiGeometry, Point, Polygon
from lxml import etree
from lxml.etree import XMLSyntaxError
from pygeoif.geometry import (
    GeometryCollection,
    LineString as PyLineString,
    Point as PyPoint,
    Polygon as PyPolygon,
)

NodeType = Literal["document", "folder", "placemark"]
GeometryType = Literal["point", "line", "polygon", "none"]

KML_NS = "http://www.opengis.net/kml/2.2"
NSMAP = {"kml": KML_NS}

STANDARD_COLUMNS = (
    "folder_path",
    "name",
    "description",
    "latitude",
    "longitude",
    "altitude",
    "geometry_type",
    "coordinates",
)

__all__ = [
    "KmlImportResult",
    "KmlTreeNode",
    "PlacemarkRecord",
    "STANDARD_COLUMNS",
    "iter_tree_nodes",
    "parse_kml",
    "parse_kmz",
    "parse_kml_file",
    "parse_kmz_file",
    "placemarks_under_nodes",
]


@dataclass
class PlacemarkRecord:
    """Exportable fields extracted from a KML Placemark."""

    node_id: str
    folder_path: str
    name: str
    description: Optional[str]
    latitude: Optional[float]
    longitude: Optional[float]
    altitude: Optional[float]
    geometry_type: GeometryType
    coordinates: str
    extended_data: dict[str, str] = field(default_factory=dict)


@dataclass
class KmlTreeNode:
    """Node in the KML document/folder/placemark hierarchy."""

    id: str
    name: str
    node_type: NodeType
    parent_id: Optional[str] = None
    children: list["KmlTreeNode"] = field(default_factory=list)


@dataclass
class KmlImportResult:
    """Outcome of parsing a KMZ or KML file."""

    document_name: str
    tree: list[KmlTreeNode]
    records: dict[str, PlacemarkRecord]
    skipped: list[str] = field(default_factory=list)


class _ParseContext:
    """Mutable state used while walking a KML hierarchy."""

    def __init__(self) -> None:
        self.records: dict[str, PlacemarkRecord] = {}
        self.skipped: list[str] = []
        self._counter = 0
        self._path_stack: list[str] = []

    def next_id(self, parent_id: Optional[str]) -> str:
        """Return a unique node id scoped under a parent."""
        node_id = f"{parent_id}/{self._counter}" if parent_id else str(self._counter)
        self._counter += 1
        return node_id

    @property
    def folder_path(self) -> str:
        """Return the current ancestor path joined for export."""
        return " / ".join(self._path_stack)


def _format_coord_tuple(coord: tuple[float, ...]) -> str:
    """Format a KML coordinate tuple as lon,lat[,alt]."""
    if len(coord) >= 3:
        return f"{coord[0]},{coord[1]},{coord[2]}"
    if len(coord) >= 2:
        return f"{coord[0]},{coord[1]}"
    return ""


def _first_vertex(
    raw_coords: list[tuple[float, ...]],
) -> tuple[Optional[float], Optional[float], Optional[float]]:
    """Return lon, lat, alt from the first coordinate tuple."""
    if not raw_coords:
        return None, None, None
    coord = raw_coords[0]
    lon = coord[0] if len(coord) >= 1 else None
    lat = coord[1] if len(coord) >= 2 else None
    alt = coord[2] if len(coord) >= 3 else None
    return lat, lon, alt


def _extract_raw_coords(geometry: object) -> tuple[GeometryType, list[tuple[float, ...]]]:
    """Extract geometry type and raw lon/lat/alt tuples from a placemark geometry."""
    if geometry is None:
        return "none", []

    if isinstance(geometry, Point):
        return "point", [tuple(c) for c in geometry.coords]

    if isinstance(geometry, PyPoint):
        return "point", [(geometry.x, geometry.y)]

    if isinstance(geometry, LineString):
        return "line", [tuple(c) for c in geometry.coords]

    if isinstance(geometry, PyLineString):
        return "line", [tuple(c) for c in geometry.coords]

    if isinstance(geometry, Polygon):
        if not geometry.coords:
            return "polygon", []
        return "polygon", [tuple(c) for c in geometry.coords[0]]

    if isinstance(geometry, PyPolygon):
        if geometry.exterior is None:
            return "polygon", []
        return "polygon", [tuple(c) for c in geometry.exterior.coords]

    if isinstance(geometry, (MultiGeometry, GeometryCollection)):
        sub_geometries = list(geometry.geoms if hasattr(geometry, "geoms") else ())
        combined: list[tuple[float, ...]] = []
        geom_type: GeometryType = "none"
        for sub_geometry in sub_geometries:
            sub_type, sub_coords = _extract_raw_coords(sub_geometry)
            if sub_type != "none":
                geom_type = sub_type
            combined.extend(sub_coords)
        return geom_type, combined

    return "none", []


def _build_placemark_record(
    node_id: str,
    name: str,
    description: Optional[str],
    geometry: object,
    context: _ParseContext,
) -> PlacemarkRecord:
    """Build an export record from a placemark's metadata and geometry."""
    geom_type, raw_coords = _extract_raw_coords(geometry)
    lat, lon, alt = _first_vertex(raw_coords)
    coord_str = "; ".join(part for part in (_format_coord_tuple(c) for c in raw_coords) if part)

    return PlacemarkRecord(
        node_id=node_id,
        folder_path=context.folder_path,
        name=name,
        description=description,
        latitude=lat,
        longitude=lon,
        altitude=alt,
        geometry_type=geom_type,
        coordinates=coord_str,
    )


def _placemark_node(
    placemark: Placemark,
    parent_id: Optional[str],
    context: _ParseContext,
) -> KmlTreeNode:
    """Build a placemark tree node and store its export record."""
    node_id = context.next_id(parent_id)
    name = placemark.name or "Unnamed placemark"
    context.records[node_id] = _build_placemark_record(
        node_id,
        name,
        placemark.description,
        placemark.geometry,
        context,
    )
    return KmlTreeNode(
        id=node_id,
        name=name,
        node_type="placemark",
        parent_id=parent_id,
    )


def _container_node(
    container: Document | Folder,
    parent_id: Optional[str],
    context: _ParseContext,
) -> KmlTreeNode:
    """Build a document or folder tree node and recurse into its children."""
    node_id = context.next_id(parent_id)
    node_type: NodeType = "document" if isinstance(container, Document) else "folder"
    label = container.name or ("Document" if node_type == "document" else "Folder")
    node = KmlTreeNode(
        id=node_id,
        name=label,
        node_type=node_type,
        parent_id=parent_id,
    )

    context._path_stack.append(label)
    for feature in container.features:
        if isinstance(feature, Placemark):
            node.children.append(_placemark_node(feature, node_id, context))
        elif isinstance(feature, (Document, Folder)):
            node.children.append(_container_node(feature, node_id, context))
    context._path_stack.pop()

    return node


def _build_tree(kml_root: KML) -> tuple[list[KmlTreeNode], dict[str, PlacemarkRecord], list[str]]:
    """Parse a KML root element into a hierarchy and placemark records."""
    context = _ParseContext()
    tree: list[KmlTreeNode] = []

    for feature in kml_root.features:
        if isinstance(feature, Placemark):
            tree.append(_placemark_node(feature, None, context))
        elif isinstance(feature, (Document, Folder)):
            tree.append(_container_node(feature, None, context))

    return tree, context.records, context.skipped


def _document_name(kml_root: KML, tree: list[KmlTreeNode]) -> str:
    """Return the first document or folder name, or a default title."""
    for node in tree:
        if node.node_type in ("document", "folder") and node.name:
            return node.name
    for feature in kml_root.features:
        if isinstance(feature, (Document, Folder)) and feature.name:
            return feature.name
    return "Imported KML"


def _extract_kml_bytes(data: bytes) -> bytes:
    """Read the primary KML entry from a KMZ archive."""
    with zipfile.ZipFile(BytesIO(data)) as archive:
        kml_names = [
            name
            for name in archive.namelist()
            if name.lower().endswith(".kml") and not name.startswith("__MACOSX/")
        ]
        if not kml_names:
            raise ValueError("KMZ archive does not contain a KML file.")

        preferred = next(
            (name for name in kml_names if PurePosixPath(name).name.lower() == "doc.kml"),
            kml_names[0],
        )
        return archive.read(preferred)


_XSI_PREFIX_RE = re.compile(r"xsi:", re.IGNORECASE)
_XMLNS_XSI_RE = re.compile(r"xmlns:xsi\s*=", re.IGNORECASE)
_KML_OPEN_TAG_RE = re.compile(r"(<kml\b)", re.IGNORECASE)
_XSI_ATTR_RE = re.compile(r"""\s+xsi:[\w-]+=(['"])[^'"]*\1""", re.IGNORECASE)


def _sanitize_kml_bytes(kml_bytes: bytes) -> bytes:
    """Fix common KML XML issues that break strict parsers."""
    text = kml_bytes.decode("utf-8", errors="replace")

    if _XSI_PREFIX_RE.search(text) and not _XMLNS_XSI_RE.search(text):
        text = _KML_OPEN_TAG_RE.sub(
            r'\1 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"',
            text,
            count=1,
        )

    return text.encode("utf-8")


def _strip_xsi_attributes(kml_bytes: bytes) -> bytes:
    """Remove xsi-prefixed attributes when namespace repair is insufficient."""
    text = kml_bytes.decode("utf-8", errors="replace")
    return _XSI_ATTR_RE.sub("", text).encode("utf-8")


def _parse_kml_root(kml_bytes: bytes) -> KML:
    """Parse KML bytes, applying lightweight XML repairs when needed."""
    attempts = (
        kml_bytes,
        _sanitize_kml_bytes(kml_bytes),
        _strip_xsi_attributes(kml_bytes),
    )
    seen: set[bytes] = set()
    last_exc: Exception | None = None

    for attempt in attempts:
        if attempt in seen:
            continue
        seen.add(attempt)
        try:
            return KML.from_string(attempt)
        except (ValueError, TypeError, XMLSyntaxError) as exc:
            last_exc = exc

    if last_exc is None:
        raise ValueError("Could not parse KML content.")
    raise last_exc


def _local_name(tag: str) -> str:
    """Return the XML local name without namespace prefix."""
    if "}" in tag:
        return tag.rsplit("}", 1)[-1]
    return tag


def _element_text(element: etree._Element) -> str:
    """Return stripped text content of an XML element."""
    if element.text is None:
        return ""
    return element.text.strip()


def _extended_data_from_element(placemark_el: etree._Element) -> dict[str, str]:
    """Extract ExtendedData SimpleData and Data values from a Placemark element."""
    result: dict[str, str] = {}

    for child in placemark_el:
        if _local_name(child.tag) != "ExtendedData":
            continue
        for data_el in child:
            local = _local_name(data_el.tag)
            if local == "SchemaData":
                for simple_el in data_el:
                    if _local_name(simple_el.tag) != "SimpleData":
                        continue
                    name = simple_el.get("name")
                    if name:
                        result[name] = _element_text(simple_el)
            elif local == "Data":
                name = data_el.get("name")
                if not name:
                    continue
                value_el = next(
                    (v for v in data_el if _local_name(v.tag) == "value"),
                    None,
                )
                result[name] = _element_text(value_el) if value_el is not None else ""

    return result


def _placemark_elements_in_order(root: etree._Element) -> list[etree._Element]:
    """Return Placemark elements in document order (depth-first)."""
    elements: list[etree._Element] = []

    def walk(element: etree._Element) -> None:
        if _local_name(element.tag) == "Placemark":
            elements.append(element)
            return
        for child in element:
            walk(child)

    walk(root)
    return elements


def _merge_extended_data_with_tree(
    tree: list[KmlTreeNode],
    records: dict[str, PlacemarkRecord],
    kml_bytes: bytes,
) -> None:
    """Attach ExtendedData fields to placemark records matched by document order."""
    try:
        root = etree.fromstring(kml_bytes)
    except etree.XMLSyntaxError:
        return

    placemark_ids: list[str] = []

    def collect_ids(nodes: list[KmlTreeNode]) -> None:
        for node in nodes:
            if node.node_type == "placemark":
                placemark_ids.append(node.id)
            collect_ids(node.children)

    collect_ids(tree)
    xml_placemarks = _placemark_elements_in_order(root)

    for node_id, placemark_el in zip(placemark_ids, xml_placemarks):
        record = records.get(node_id)
        if record is None:
            continue
        record.extended_data.update(_extended_data_from_element(placemark_el))


def iter_tree_nodes(nodes: list[KmlTreeNode]) -> list[KmlTreeNode]:
    """Return all nodes in a KML tree in depth-first order."""
    flattened: list[KmlTreeNode] = []
    for node in nodes:
        flattened.append(node)
        flattened.extend(iter_tree_nodes(node.children))
    return flattened


def placemarks_under_nodes(
    tree: list[KmlTreeNode],
    records: dict[str, PlacemarkRecord],
    selected_node_ids: set[str],
) -> list[PlacemarkRecord]:
    """Return placemarks that are descendants of any selected node.

    Args:
        tree: Parsed KML hierarchy roots.
        records: Placemark records keyed by node id.
        selected_node_ids: User-selected document, folder, or placemark ids.

    Returns:
        list[PlacemarkRecord]: Matching placemark records in tree order.
    """
    if not selected_node_ids:
        return []

    result: list[PlacemarkRecord] = []
    seen: set[str] = set()

    def walk(nodes: list[KmlTreeNode], under_selection: bool) -> None:
        for node in nodes:
            active = under_selection or node.id in selected_node_ids
            if node.node_type == "placemark" and active:
                record = records.get(node.id)
                if record is not None and node.id not in seen:
                    seen.add(node.id)
                    result.append(record)
            walk(node.children, active)

    walk(tree, False)
    return result


def parse_kml(data: bytes | str, *, filename: str = "import.kml") -> KmlImportResult:
    """Parse raw KML bytes or text into a tree and placemark records.

    Args:
        data: KML file contents.
        filename: Source filename used in error messages.

    Returns:
        KmlImportResult: Parsed hierarchy and export records.

    Raises:
        ValueError: If the KML content cannot be parsed.
    """
    if isinstance(data, str):
        kml_bytes = data.encode("utf-8")
    else:
        kml_bytes = data

    try:
        kml_root = _parse_kml_root(kml_bytes)
    except (ValueError, TypeError, XMLSyntaxError) as exc:
        raise ValueError(f"Could not parse KML file '{filename}': {exc}") from exc

    tree, records, skipped = _build_tree(kml_root)
    _merge_extended_data_with_tree(tree, records, kml_bytes)

    return KmlImportResult(
        document_name=_document_name(kml_root, tree),
        tree=tree,
        records=records,
        skipped=skipped,
    )


def parse_kmz(data: bytes, *, filename: str = "import.kmz") -> KmlImportResult:
    """Parse a KMZ archive into a tree and placemark records.

    Args:
        data: KMZ file contents.
        filename: Source filename used in error messages.

    Returns:
        KmlImportResult: Parsed hierarchy and export records.

    Raises:
        ValueError: If the KMZ content cannot be parsed.
    """
    try:
        kml_bytes = _extract_kml_bytes(data)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ValueError(f"Could not read KMZ file '{filename}': {exc}") from exc

    return parse_kml(kml_bytes, filename=filename)


def parse_kml_file(path: str) -> KmlImportResult:
    """Parse a KML file from disk.

    Args:
        path: Path to a ``.kml`` file.

    Returns:
        KmlImportResult: Parsed hierarchy and export records.
    """
    file_path = PurePosixPath(path)
    data = open(path, "rb").read()
    return parse_kml(data, filename=file_path.name)


def parse_kmz_file(path: str) -> KmlImportResult:
    """Parse a KMZ file from disk.

    Args:
        path: Path to a ``.kmz`` file.

    Returns:
        KmlImportResult: Parsed hierarchy and export records.
    """
    file_path = PurePosixPath(path)
    data = open(path, "rb").read()
    return parse_kmz(data, filename=file_path.name)
