import re
import math
from shapely.geometry import Polygon, LineString, Point
from shapely.strtree import STRtree
from shapely.validation import make_valid


# Canonical entity types (11 universal cadastral categories)
ENTITY_TYPES = (
    "PLOT",
    "ROAD",
    "ROAD_BOUNDARY",
    "ADJACENT_PROPERTY",
    "BUILDING",
    "OPEN_SPACE",
    "WATER_BODY",
    "UTILITY_CORRIDOR",
    "SURVEY_BOUNDARY",
    "LANDMARK",
    "ANNOTATION",
)

# Keyword rules for semantic classification (order matters: more specific first)
SEMANTIC_KEYWORD_RULES = [
    ("WATER_BODY", (
        "CANAL", "DRAINAGE", "DRAIN", "NALA", "NULLAH", "WATER BODY", "WATERBODY",
        "POND", "LAKE", "RIVER", "STREAM", "CREEK", "WELL", "SUMP", "STP", "SWD",
        "STORM WATER", "CULVERT", "RESERVOIR"
    )),
    ("UTILITY_CORRIDOR", (
        "UTILITY", "HT LINE", "LT LINE", "HIGH TENSION", "POWER LINE", "ELECTRIC",
        "TRANSFORMER", "SUB-STATION", "SUBSTATION", "WATER LINE", "SEWER", "GAS LINE",
        "PIPELINE", "CABLE", "EASEMENT", "OHT", "OVERHEAD TANK", "BOREWELL"
    )),
    ("BUILDING", (
        "BUILDING", "BLDG", "STRUCTURE", "HOUSE", "RESIDENCE", "SHED", "CLUB HOUSE",
        "CLUBHOUSE", "OFFICE", "SECURITY", "CABIN", "TOWER", "APARTMENT", "VILLA",
        "GODOWN", "WAREHOUSE", "SHOP", "KIOSK", "PUMP ROOM", "GENERATOR ROOM"
    )),
    ("OPEN_SPACE", (
        "OPEN SPACE", "PLAY GROUND", "PLAYGROUND", "AMENITY", "GARDEN", "PARK",
        "GREEN BELT", "RESERVED", "RESERVATION", "R.G.", "CA SITE", "CIVIC AMENITY",
        "TOT LOT", "RECREATION"
    )),
    ("ADJACENT_PROPERTY", (
        "ADJACENT", "NEIGHBOUR", "NEIGHBOR", "SURVEY NO", "SY NO", "S.NO", "GUT NO",
        "KHASRA", "OTHER LAND", "BELONGING TO", "ADJOINING", "PRIVATE LAND",
        "AGRICULTURAL LAND", "GOVT LAND"
    )),
    ("SURVEY_BOUNDARY", (
        "COMPOUND WALL", "COMPOUND", "SITE BOUNDARY", "SURVEY BOUNDARY",
        "PROJECT BOUNDARY", "PROPERTY LINE", "FENCING", "FENCE", "PERIMETER"
    )),
    ("ROAD", (
        "ROAD", "RD", "STREET", "AVENUE", "HIGHWAY", "LANE", "DRIVEWAY",
        "APPROACH", "CONNECTING", "CARRIAGEWAY", "RIGHT OF WAY", "R.O.W", "ROW",
        "PATHWAY", "PASSAGE"
    )),
    ("LANDMARK", (
        "LANDMARK", "GATE", "ENTRY", "EXIT", "ENTRANCE", "TEMPLE", "MOSQUE",
        "CHURCH", "STATUE", "BENCHMARK", "PILLAR", "STONE", "TREE", "JUNCTION",
        "CIRCLE", "CHOWK"
    )),
]

NORTH_KEYWORDS = ("NORTH", "N↑", "N ↑")
SCALE_REGEX = re.compile(r'(?:SCALE\s*[:=-]?\s*1\s*[:/]\s*\d+|1\s*:\s*\d{2,5}|NTS|NOT\s+TO\s+SCALE)', re.IGNORECASE)
ROAD_WIDTH_REGEX = re.compile(r'(\d+(?:\.\d+)?)\s*(?:FT|FEET|M|MTR|METER|METERS|\'|")\s*(?:WIDE\s*)?(?:ROAD|RD|LANE|ROW|STREET|APPROACH)?', re.IGNORECASE)


def classify_text_span(text):
    """
    Classifies a text/OCR span into one of the semantic cadastral categories
    without inventing missing data. Returns (entity_type, metadata_dict) or (None, {}).
    """
    if not text:
        return None, {}
    txt = str(text).strip()
    upper = txt.upper()

    # Check North arrow / Scale / Dimension annotations
    if SCALE_REGEX.search(txt):
        return "ANNOTATION", {"annotationType": "SCALE", "rawText": txt}

    if any(nk == upper or upper.startswith(nk + " ") or ("NORTH" in upper and len(upper) <= 18) for nk in NORTH_KEYWORDS):
        return "ANNOTATION", {"annotationType": "NORTH_ARROW", "rawText": txt}

    if "EPSG" in upper or "LOCAL_PROJECTED" in upper or "AREA STATEMENT" in upper or "LEGEND" in upper:
        return "ANNOTATION", {"annotationType": "METADATA", "rawText": txt}

    for entity_type, keywords in SEMANTIC_KEYWORD_RULES:
        for kw in keywords:
            # Use word-boundary-safe check for short tokens like RD
            if len(kw) <= 3:
                if re.search(rf'(?:^|\b){re.escape(kw)}(?:\b|$)', upper):
                    meta = {"matchedKeyword": kw, "rawText": txt}
                    if entity_type == "ROAD":
                        meta.update(_extract_road_attributes(txt))
                    return entity_type, meta
            elif kw in upper:
                meta = {"matchedKeyword": kw, "rawText": txt}
                if entity_type == "ROAD":
                    meta.update(_extract_road_attributes(txt))
                return entity_type, meta

    return None, {}


def _extract_road_attributes(text):
    """Extracts explicit road width and road class from text if present. Never invents."""
    upper = text.upper()
    road_class = None
    if any(k in upper for k in ("EXTERNAL", "MAIN", "HIGHWAY", "ARTERIAL", "OUTER", "PUBLIC")):
        road_class = "EXTERNAL"
    elif any(k in upper for k in ("CONNECTING", "APPROACH", "LINK", "ACCESS")):
        road_class = "CONNECTING"
    elif any(k in upper for k in ("INTERNAL", "LAYOUT", "SERVICE")):
        road_class = "INTERNAL"

    width_val = None
    width_unit = None
    m = re.search(r'(\d+(?:\.\d+)?)\s*(FT|FEET|\'|M|MTR|METER|METERS)\b', upper)
    if m:
        try:
            width_val = float(m.group(1))
            u = m.group(2)
            width_unit = "ft" if u in ("FT", "FEET", "'") else "m"
        except ValueError:
            pass

    out = {}
    if road_class:
        out["roadClass"] = road_class
    if width_val is not None:
        out["explicitWidthValue"] = width_val
        out["explicitWidthUnit"] = width_unit
    return out


def to_canonical_coords(coords, cx_origin, cy_origin, pts_per_m):
    """Converts source document coordinates into canonical LOCAL_PROJECTED meters."""
    if not coords:
        return []
    return [
        [round((float(x) - cx_origin) / pts_per_m, 2), round((cy_origin - float(y)) / pts_per_m, 2)]
        for x, y in coords
    ]


MEASUREMENT_STATES = (
    "VERIFIED",
    "CALCULATED",
    "UNCALIBRATED",
    "REQUIRES_REVIEW",
    "UNAVAILABLE",
)


def export_rfc7946_geojson(local_feature_collection, anchor_lat=0.0, anchor_lon=0.0, georeferenced=False):
    """
    Transforms an internal LOCAL_PROJECTED (meters) FeatureCollection into
    RFC 7946 WGS84 [longitude, latitude] coordinates without mutating the internal model.
    Preserves all feature IDs, properties, and measurement metadata.
    """
    lat0 = float(anchor_lat)
    lon0 = float(anchor_lon)
    meters_per_deg_lat = 111320.0
    meters_per_deg_lon = max(1e-6, 111320.0 * math.cos(math.radians(lat0)))

    def _transform_pt(pt):
        x_m, y_m = float(pt[0]), float(pt[1])
        lon = round(lon0 + (x_m / meters_per_deg_lon), 8)
        lat = round(lat0 + (y_m / meters_per_deg_lat), 8)
        return [lon, lat]

    def _transform_geom(geom):
        gtype = geom.get("type")
        coords = geom.get("coordinates")
        if gtype == "Point":
            return {"type": "Point", "coordinates": _transform_pt(coords)}
        if gtype == "LineString":
            return {"type": "LineString", "coordinates": [_transform_pt(p) for p in coords]}
        if gtype == "Polygon":
            return {"type": "Polygon", "coordinates": [[_transform_pt(p) for p in ring] for ring in coords]}
        return geom

    transformed_features = []
    for feat in local_feature_collection.get("features", []):
        props = dict(feat.get("properties") or {})
        props["sourceLocalCrs"] = "LOCAL_PROJECTED_METERS"
        transformed_features.append({
            "type": "Feature",
            "id": feat.get("id"),
            "geometry": _transform_geom(feat.get("geometry") or {}),
            "properties": props,
        })

    meta = dict(local_feature_collection.get("metadata") or {})
    meta.update({
        "crsStandard": "RFC_7946_WGS84",
        "rfc7946Compliant": True,
        "coordinateSystem": "WGS84",
        "units": "degrees",
        "georeferenced": bool(georeferenced),
        "referenceAnchor": {"latitude": lat0, "longitude": lon0},
        "transformedFrom": "LOCAL_PROJECTED_METERS",
    })

    return {
        "type": "FeatureCollection",
        "metadata": meta,
        "features": transformed_features,
    }


def build_geojson_feature(
    feature_id,
    entity_type,
    geometry_type,
    canonical_coordinates,
    source_document,
    source_page,
    extraction_method,
    confidence,
    verification_status,
    labels=None,
    measurements=None,
    measurement_state="CALCULATED",
    source_coordinates=None,
    extra_properties=None,
):
    """
    Builds a single GeoJSON Feature conforming to Sky Cadastral data integrity rules.
    """
    props = {
        "featureId": feature_id,
        "entity_type": entity_type,
        "entityType": entity_type,
        "geometryType": geometry_type,
        "sourceDocument": source_document,
        "sourcePage": int(source_page) if source_page else 1,
        "extractionMethod": extraction_method,
        "confidence": round(float(confidence), 3) if confidence is not None else None,
        "verificationStatus": verification_status,
        "measurementState": measurement_state,
        "labels": labels if labels is not None else [],
        "measurements": measurements if measurements is not None else {},
    }
    if source_coordinates is not None:
        props["sourceCoordinates"] = source_coordinates
    if extra_properties:
        props.update(extra_properties)

    return {
        "type": "Feature",
        "id": feature_id,
        "geometry": {
            "type": geometry_type,
            "coordinates": canonical_coordinates,
        },
        "properties": props,
    }


def classify_non_plot_features(
    all_polys,
    used_poly_indices,
    all_spans,
    unique_lines,
    parcel_polys_clean,
    open_space_polys,
    extracted_site_boundary,
    infrastructure_roads,
    infrastructure_open_spaces,
    is_inside_table_fn,
    pts_per_sqm,
    pts_per_ft,
    pts_per_m,
    cx_origin,
    cy_origin,
    page_width,
    page_height,
    source_document,
    doc_type,
    is_calibrated=True,
    raster_color_regions=None,
):
    """
    Extracts and classifies all non-plot cadastral features from vector/raster geometry and text/OCR spans.
    """
    default_method = "RASTER_CONTOUR" if doc_type in ("RASTER_PDF", "RASTER_IMAGE") else (
        "HYBRID_FUSION" if doc_type == "HYBRID_PDF" else "VECTOR_PATH"
    )
    text_method = "RASTER_OCR" if doc_type in ("RASTER_PDF", "RASTER_IMAGE") else "VECTOR_TEXT"
    poly_meas_state = "CALCULATED" if is_calibrated else "UNCALIBRATED"
    poly_verif_status = "DETECTED" if is_calibrated else "UNCALIBRATED"

    buildings = []
    water_bodies = []
    utility_corridors = []
    adjacent_properties = []
    survey_boundaries = []
    landmarks = []
    annotations = []
    road_boundaries = []
    unmatched_polygons = []
    extra_geojson_features = []

    # 1. Collect semantic text/OCR spans
    semantic_spans = []
    road_label_spans = []
    for s in all_spans:
        txt = s.get("text", "").strip()
        if not txt or is_inside_table_fn(s["cx"], s["cy"]):
            continue
        etype, meta = classify_text_span(txt)
        if etype is None:
            continue
        entry = {
            "entityType": etype,
            "text": txt,
            "cx": s["cx"],
            "cy": s["cy"],
            "pt": Point(s["cx"], s["cy"]),
            "page_idx": s.get("page_idx", 0),
            "confidence": s.get("ocrConfidence", 0.95),
            "extractionMethod": s.get("extractionMethod", text_method),
            "meta": meta,
        }
        semantic_spans.append(entry)
        if etype == "ROAD":
            road_label_spans.append(entry)

    # Enrich already-extracted infrastructure_roads with nearby road labels / widths (never invent!)
    for r_idx, road_item in enumerate(infrastructure_roads):
        coords = road_item.get("coordinates") or []
        if len(coords) >= 4:
            r_poly = Polygon(coords)
            if not r_poly.is_valid:
                r_poly = make_valid(r_poly)
            matched_labels = []
            road_class = "INTERNAL" if "Internal" in road_item.get("name", "") else None
            width_ft = None
            width_m = None
            for rl in road_label_spans:
                if r_poly.distance(rl["pt"]) <= 45.0:
                    matched_labels.append(rl["text"])
                    if rl["meta"].get("roadClass"):
                        road_class = rl["meta"]["roadClass"]
                    if rl["meta"].get("explicitWidthValue") is not None:
                        val = rl["meta"]["explicitWidthValue"]
                        unit = rl["meta"]["explicitWidthUnit"]
                        if unit == "ft":
                            width_ft = val
                            width_m = round(val / 3.28084, 2)
                        else:
                            width_m = val
                            width_ft = round(val * 3.28084, 2)
            if matched_labels:
                road_item["name"] = matched_labels[0]
                road_item["labels"] = list(dict.fromkeys(matched_labels))
            if road_class:
                road_item["roadClass"] = road_class
            if width_ft is not None:
                road_item["widthFt"] = width_ft
                road_item["widthM"] = width_m
            road_item["canonicalGeometry"] = to_canonical_coords(coords, cx_origin, cy_origin, pts_per_m)

    # 2. Match unused polygons against semantic labels & geometric heuristics
    assigned_span_indices = set()
    blocks_union_polys = parcel_polys_clean + open_space_polys

    for idx, poly in enumerate(all_polys):
        if idx in used_poly_indices:
            continue
        if is_inside_table_fn(poly.centroid.x, poly.centroid.y):
            continue

        coords = [[round(float(x), 2), round(float(y), 2)] for x, y in poly.exterior.coords]
        canon_coords = to_canonical_coords(coords, cx_origin, cy_origin, pts_per_m)
        raw_area_pt2 = round(poly.area, 2)
        calc_sqm = round(poly.area / pts_per_sqm, 2) if is_calibrated else None
        calc_sqft = round(calc_sqm * 10.7639, 2) if calc_sqm is not None else None
        bounds = poly.bounds
        bw = bounds[2] - bounds[0]
        bh = bounds[3] - bounds[1]
        aspect = max(bw, bh) / (min(bw, bh) + 0.001)

        # Find best matching semantic span inside or within 25pt
        best_span = None
        best_span_idx = None
        best_dist = float("inf")
        for s_idx, sp in enumerate(semantic_spans):
            if sp["entityType"] == "ANNOTATION":
                continue
            d = 0.0 if poly.contains(sp["pt"]) else poly.distance(sp["pt"])
            if d <= 25.0 and d < best_dist:
                best_dist = d
                best_span = sp
                best_span_idx = s_idx

        # Check raster color hint if available
        color_class_hint = None
        if raster_color_regions:
            for cr in raster_color_regions:
                try:
                    cr_poly = Polygon(cr["coords"])
                    if cr_poly.is_valid and poly.intersects(cr_poly):
                        inter_a = poly.intersection(cr_poly).area
                        if inter_a > 0.4 * min(poly.area, cr_poly.area):
                            color_class_hint = cr["regionClass"]
                            break
                except Exception:
                    pass

        etype = None
        conf = 0.72
        labels = []
        extra_props = {}
        page_num = 1

        if best_span is not None:
            etype = best_span["entityType"]
            conf = min(0.95, float(best_span["confidence"]))
            labels = [best_span["text"]]
            page_num = best_span["page_idx"] + 1
            assigned_span_indices.add(best_span_idx)
            extra_props.update({k: v for k, v in best_span["meta"].items() if k != "rawText"})
        elif color_class_hint:
            etype = color_class_hint
            conf = 0.74
        elif any(p.contains(poly) for p in parcel_polys_clean) and 15.0 <= poly.area <= 2500.0:
            # Small enclosed footprint strictly inside a plot parcel -> likely existing building/structure
            etype = "BUILDING"
            conf = 0.68

        if etype is None:
            unmatched_polygons.append({
                "tempId": f"UNKNOWN_POLY_{idx+1}",
                "polygonGeometry": coords,
                "canonicalGeometry": canon_coords,
                "rawAreaPt2": raw_area_pt2,
                "calculatedAreaSqm": calc_sqm,
                "measurementState": poly_meas_state,
                "verificationStatus": "NEEDS_REVIEW",
            })
            continue

        used_poly_indices.add(idx)
        item = {
            "id": f"{etype.lower().replace('_', '-')}-{idx+1}",
            "name": labels[0] if labels else f"{etype.replace('_', ' ').title()} {idx+1}",
            "entityType": etype,
            "coordinates": coords,
            "canonicalGeometry": canon_coords,
            "bounds": [round(bounds[0], 2), round(bounds[1], 2), round(bw, 2), round(bh, 2)],
            "rawAreaPt2": raw_area_pt2,
            "calculatedAreaSqm": calc_sqm,
            "calculatedAreaSqft": calc_sqft,
            "measurementState": poly_meas_state,
            "labels": labels,
            "confidence": round(conf, 3),
            "extractionMethod": default_method,
            "sourcePage": page_num,
            **extra_props,
        }

        if etype == "BUILDING":
            buildings.append(item)
        elif etype == "WATER_BODY":
            water_bodies.append(item)
        elif etype == "UTILITY_CORRIDOR":
            utility_corridors.append(item)
        elif etype == "ADJACENT_PROPERTY":
            adjacent_properties.append(item)
        elif etype == "SURVEY_BOUNDARY":
            survey_boundaries.append(item)
        elif etype == "LANDMARK":
            landmarks.append(item)
        elif etype == "OPEN_SPACE":
            infrastructure_open_spaces.append(item)
        elif etype == "ROAD":
            infrastructure_roads.append(item)

        if etype not in ("ROAD", "OPEN_SPACE"):
            extra_geojson_features.append(
                build_geojson_feature(
                    feature_id=item["id"],
                    entity_type=etype,
                    geometry_type="Polygon",
                    canonical_coordinates=[canon_coords],
                    source_document=source_document,
                    source_page=page_num,
                    extraction_method=default_method,
                    confidence=conf,
                    verification_status=poly_verif_status,
                    labels=labels,
                    measurements={"rawAreaPt2": raw_area_pt2, **({"areaSqm": calc_sqm, "areaSqft": calc_sqft} if is_calibrated else {})},
                    measurement_state=poly_meas_state,
                    source_coordinates=[coords],
                    extra_properties=extra_props,
                )
            )

    # 3. Extract Road Boundaries (LineStrings) and Utility/Boundary lines from non-parcel segments
    line_geoms = []
    for g in unique_lines:
        if g.length < 10.0 or is_inside_table_fn(g.centroid.x, g.centroid.y):
            continue
        line_geoms.append(g)

    road_polys = [Polygon(r["coordinates"]) for r in infrastructure_roads if len(r.get("coordinates", [])) >= 4]
    for r_idx, r_poly in enumerate(road_polys):
        if not r_poly.is_valid:
            continue
        coords = list(r_poly.exterior.coords)
        if len(coords) >= 2:
            canon_line = to_canonical_coords(coords, cx_origin, cy_origin, pts_per_m)
            len_m = round(r_poly.exterior.length / pts_per_m, 2)
            rb_id = f"road-boundary-{r_idx+1}"
            road_item = infrastructure_roads[r_idx]
            rb_labels = road_item.get("labels", [road_item.get("name", f"Road Boundary {r_idx+1}")])
            rb_obj = {
                "id": rb_id,
                "name": f"{road_item.get('name', 'Road')} Boundary",
                "entityType": "ROAD_BOUNDARY",
                "coordinates": [[round(float(x), 2), round(float(y), 2)] for x, y in coords],
                "canonicalGeometry": canon_line,
                "lengthM": len_m,
                "lengthFt": round(len_m * 3.28084, 2),
                "labels": rb_labels,
                "confidence": 0.88,
                "extractionMethod": "TOPOLOGICAL_DERIVATION",
            }
            road_boundaries.append(rb_obj)
            extra_geojson_features.append(
                build_geojson_feature(
                    feature_id=rb_id,
                    entity_type="ROAD_BOUNDARY",
                    geometry_type="LineString",
                    canonical_coordinates=canon_line,
                    source_document=source_document,
                    source_page=1,
                    extraction_method="TOPOLOGICAL_DERIVATION",
                    confidence=0.88,
                    verification_status="DETECTED",
                    labels=rb_labels,
                    measurements={"lengthM": len_m, "lengthFt": rb_obj["lengthFt"]},
                    source_coordinates=rb_obj["coordinates"],
                )
            )

    # 4. Emit GeoJSON features for infrastructure_roads, infrastructure_open_spaces, and siteBoundary
    for r_idx, r in enumerate(infrastructure_roads):
        coords = r.get("coordinates") or []
        if len(coords) < 4:
            continue
        canon = r.get("canonicalGeometry") or to_canonical_coords(coords, cx_origin, cy_origin, pts_per_m)
        r["canonicalGeometry"] = canon
        canon_holes = [to_canonical_coords(h, cx_origin, cy_origin, pts_per_m) for h in (r.get("interiors") or [])]
        poly_coords = [canon] + canon_holes if canon_holes else [canon]
        meas = {"areaSqm": r.get("calculatedAreaSqm"), "areaSqft": r.get("calculatedAreaSqft")}
        if r.get("widthFt") is not None:
            meas["widthFt"] = r["widthFt"]
            meas["widthM"] = r["widthM"]
        extra_geojson_features.append(
            build_geojson_feature(
                feature_id=r["id"],
                entity_type="ROAD",
                geometry_type="Polygon",
                canonical_coordinates=poly_coords,
                source_document=source_document,
                source_page=1,
                extraction_method="TOPOLOGICAL_DERIVATION" if "Internal" in r.get("name", "") else default_method,
                confidence=0.86,
                verification_status=poly_verif_status,
                labels=r.get("labels", [r.get("name", "")]),
                measurements=meas if is_calibrated else {},
                measurement_state=poly_meas_state,
                source_coordinates=[coords],
                extra_properties={k: v for k, v in (("roadClass", r.get("roadClass")),) if v},
            )
        )

    for os_item in infrastructure_open_spaces:
        if os_item.get("id", "").startswith(("open-space-", "green-extracted-")):
            coords = os_item.get("coordinates") or []
            if len(coords) < 4:
                continue
            canon = os_item.get("canonicalGeometry") or to_canonical_coords(coords, cx_origin, cy_origin, pts_per_m)
            extra_geojson_features.append(
                build_geojson_feature(
                    feature_id=os_item["id"],
                    entity_type="OPEN_SPACE",
                    geometry_type="Polygon",
                    canonical_coordinates=[canon],
                    source_document=source_document,
                    source_page=1,
                    extraction_method=default_method,
                    confidence=0.92,
                    verification_status=poly_verif_status,
                    labels=[os_item.get("name", "Open Space")],
                    measurements={
                        "areaSqm": os_item.get("calculatedAreaSqm"),
                        "areaSqft": os_item.get("calculatedAreaSqft"),
                        "lengthFt": os_item.get("length"),
                        "widthFt": os_item.get("width"),
                    } if is_calibrated else {},
                    measurement_state=poly_meas_state,
                    source_coordinates=[coords],
                )
            )

    if extracted_site_boundary:
        sb_coords = extracted_site_boundary.get("coordinates") or []
        sb_canon = extracted_site_boundary.get("canonicalGeometry") or to_canonical_coords(sb_coords, cx_origin, cy_origin, pts_per_m)
        if len(sb_canon) >= 4:
            sb_obj = {
                "id": extracted_site_boundary.get("id", "site-boundary-extracted"),
                "name": extracted_site_boundary.get("name", "Site Boundary Envelope"),
                "entityType": "SURVEY_BOUNDARY",
                "coordinates": sb_coords,
                "canonicalGeometry": sb_canon,
                "calculatedAreaSqm": extracted_site_boundary.get("calculatedAreaSqm"),
                "calculatedAreaSqft": extracted_site_boundary.get("calculatedAreaSqft"),
                "confidence": 0.90,
                "extractionMethod": "TOPOLOGICAL_DERIVATION",
            }
            survey_boundaries.append(sb_obj)
            extra_geojson_features.append(
                build_geojson_feature(
                    feature_id=sb_obj["id"],
                    entity_type="SURVEY_BOUNDARY",
                    geometry_type="Polygon",
                    canonical_coordinates=[sb_canon],
                    source_document=source_document,
                    source_page=1,
                    extraction_method="TOPOLOGICAL_DERIVATION",
                    confidence=0.90,
                    verification_status=poly_verif_status,
                    labels=[sb_obj["name"]],
                    measurements={
                        "areaSqm": sb_obj["calculatedAreaSqm"],
                        "areaSqft": sb_obj["calculatedAreaSqft"],
                    } if is_calibrated else {},
                    measurement_state=poly_meas_state,
                    source_coordinates=[sb_coords],
                )
            )

    # 5. Unassigned semantic text/OCR spans -> Point features (Landmarks, Annotations, Road/Adjacent/Utility labels)
    for s_idx, sp in enumerate(semantic_spans):
        if s_idx in assigned_span_indices:
            continue
        etype = sp["entityType"]
        pt_canon = to_canonical_coords([(sp["cx"], sp["cy"])], cx_origin, cy_origin, pts_per_m)[0]
        pt_src = [round(sp["cx"], 2), round(sp["cy"], 2)]
        fid = f"{etype.lower().replace('_', '-')}-pt-{s_idx+1}"
        item = {
            "id": fid,
            "name": sp["text"],
            "entityType": etype,
            "point": pt_src,
            "canonicalGeometry": pt_canon,
            "labels": [sp["text"]],
            "confidence": round(float(sp["confidence"]), 3),
            "extractionMethod": sp["extractionMethod"],
            "sourcePage": sp["page_idx"] + 1,
            **{k: v for k, v in sp["meta"].items() if k != "rawText"},
        }
        if etype == "ANNOTATION":
            annotations.append(item)
        elif etype == "LANDMARK":
            landmarks.append(item)
        elif etype == "ADJACENT_PROPERTY":
            adjacent_properties.append(item)
        elif etype == "UTILITY_CORRIDOR":
            utility_corridors.append(item)
        elif etype == "WATER_BODY":
            water_bodies.append(item)
        elif etype == "BUILDING":
            buildings.append(item)
        elif etype == "SURVEY_BOUNDARY":
            survey_boundaries.append(item)
        else:
            # Skip emitting duplicate Point if already represented by a road polygon
            continue

        extra_geojson_features.append(
            build_geojson_feature(
                feature_id=fid,
                entity_type=etype,
                geometry_type="Point",
                canonical_coordinates=pt_canon,
                source_document=source_document,
                source_page=sp["page_idx"] + 1,
                extraction_method=sp["extractionMethod"],
                confidence=sp["confidence"],
                verification_status="DETECTED",
                labels=[sp["text"]],
                measurements={},
                measurement_state="UNAVAILABLE",
                source_coordinates=pt_src,
                extra_properties={k: v for k, v in sp["meta"].items() if k != "rawText"},
            )
        )

    return (
        {
            "roadBoundaries": road_boundaries,
            "buildings": buildings,
            "waterBodies": water_bodies,
            "utilityCorridors": utility_corridors,
            "adjacentProperties": adjacent_properties,
            "surveyBoundaries": survey_boundaries,
            "landmarks": landmarks,
            "annotations": annotations,
        },
        unmatched_polygons,
        extra_geojson_features,
    )


def validate_all_features(features, plot_polygons, road_polys):
    """
    Validates topology, duplicates, incomplete geometries, and spatial relationships
    across all extracted GeoJSON features.
    """
    invalid_geometries = []
    duplicate_features = []
    road_plot_overlaps = []
    seen_ids = set()
    duplicate_ids = []

    valid_count = 0
    for f in features:
        fid = f.get("id")
        if fid in seen_ids:
            duplicate_ids.append(fid)
        seen_ids.add(fid)

        geom = f.get("geometry") or {}
        gtype = geom.get("type")
        coords = geom.get("coordinates")
        if not coords:
            invalid_geometries.append({"id": fid, "reason": "EMPTY_COORDINATES"})
            continue

        try:
            if gtype == "Polygon":
                ring = coords[0] if coords and isinstance(coords[0][0], (list, tuple)) else coords
                if len(ring) < 4 or ring[0] != ring[-1]:
                    invalid_geometries.append({"id": fid, "reason": "UNCLOSED_OR_DEGENERATE_RING"})
                    continue
                poly = Polygon(ring)
                if not poly.is_valid or poly.area <= 0:
                    invalid_geometries.append({"id": fid, "reason": "INVALID_OR_ZERO_AREA_POLYGON"})
                    continue
            elif gtype == "LineString":
                if len(coords) < 2:
                    invalid_geometries.append({"id": fid, "reason": "DEGENERATE_LINESTRING"})
                    continue
                ls = LineString(coords)
                if not ls.is_valid or ls.length <= 0:
                    invalid_geometries.append({"id": fid, "reason": "INVALID_OR_ZERO_LENGTH_LINE"})
                    continue
            elif gtype == "Point":
                if len(coords) < 2:
                    invalid_geometries.append({"id": fid, "reason": "INVALID_POINT"})
                    continue
            valid_count += 1
        except Exception as e:
            invalid_geometries.append({"id": fid, "reason": f"GEOMETRY_EXCEPTION: {str(e)}"})

    # Verify road-and-plot separation (canonical space or source space)
    if plot_polygons and road_polys:
        tree = STRtree(plot_polygons)
        for r_idx, r_poly in enumerate(road_polys):
            if not r_poly.is_valid or r_poly.area <= 0:
                continue
            for p_idx in tree.query(r_poly):
                p_poly = plot_polygons[p_idx]
                if r_poly.intersects(p_poly):
                    inter_area = float(r_poly.intersection(p_poly).area)
                    if inter_area > 1.0:
                        road_plot_overlaps.append({
                            "roadIndex": r_idx,
                            "plotIndex": int(p_idx),
                            "overlapAreaPt": round(inter_area, 2),
                        })

    counts_by_type = {}
    for f in features:
        et = (f.get("properties") or {}).get("entityType", "UNKNOWN")
        counts_by_type[et] = counts_by_type.get(et, 0) + 1

    return {
        "totalFeatures": len(features),
        "validGeometryCount": valid_count,
        "invalidGeometriesCount": len(invalid_geometries),
        "invalidGeometries": invalid_geometries[:25],
        "duplicateIds": duplicate_ids,
        "duplicateFeaturesCount": len(duplicate_features),
        "roadPlotOverlapCount": len(road_plot_overlaps),
        "roadPlotOverlaps": road_plot_overlaps[:25],
        "roadPlotSeparationVerified": len(road_plot_overlaps) == 0,
        "featureCountsByType": counts_by_type,
    }
