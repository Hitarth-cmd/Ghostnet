"""
Dynamic Ecological Threat & Alert Engine
----------------------------------------
Calculates real-time, deterministic marine ecological threat metrics and alerts:
  - Dynamic Threat Index (0–100) based on proximity, drift vector alignment,
    debris hazard classification, and habitat vulnerability.
  - Precise boundary collision intercept coordinates (on polygon perimeter).
  - Approach velocity and true heading towards protected ecosystems.
  - Multi-tier dynamic severity: CRITICAL, HIGH, MEDIUM, LOW.
"""
from __future__ import annotations

import logging
import math
from typing import Any, List, Optional

from shapely.geometry import Point, shape
from shapely.ops import nearest_points

from app.geospatial.data_collector import get_all_ecological_layers

logger = logging.getLogger("ghostnet.alert_engine")

_PROXIMITY_WARNING_KM = 120.0

_FEATURE_SEVERITY_BASE = {
    "coral_reef": "CRITICAL",
    "species_sanctuary": "HIGH",
    "protected_area": "HIGH",
    "turtle_nesting": "CRITICAL",
    "whale_corridor": "HIGH",
    "dolphin_habitat": "HIGH",
    "dugong_habitat": "CRITICAL",
    "shark_habitat": "HIGH",
    "mangrove": "HIGH",
}

_FEATURE_LABELS = {
    "coral_reef": "Coral Reef Biosphere",
    "species_sanctuary": "Protected Marine Sanctuary",
    "protected_area": "Marine Protected Area (MPA)",
    "turtle_nesting": "Sea Turtle Nesting Shoreline",
    "whale_corridor": "Cetacean Migration Corridor",
    "dolphin_habitat": "Coastal Dolphin Habitat",
    "dugong_habitat": "Dugong Seagrass Sanctuary",
    "shark_habitat": "Elasmobranch Congregation Zone",
    "mangrove": "Intertidal Mangrove Wetland",
}

_RECOMMENDED_ACTIONS = {
    "CRITICAL": "IMMEDIATE RAPID INTERCEPT — Scramble cleanup vessel within 6–12h. Deploy acoustic pinger deterrents to divert megafauna. Alert regional coast guard & MPA command.",
    "HIGH": "PRIORITY LOGISTICAL RESPONSE — Mobilize field recovery vessel within 24–36h. Issue coastal notification to local artisanal fishing associations.",
    "MEDIUM": "ACTIVE TRACKING & SURVEILLANCE — Maintain high-cadence satellite monitoring. Prepare harbor containment boom for anticipated landfall.",
    "LOW": "ROUTINE MONITORING — Log drift vector into coastal watch queue. Re-evaluate on next hydrodynamic forecast update.",
}


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometers."""
    R = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = math.sin(delta_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    return 2.0 * R * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _calculate_bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate geographic heading / bearing in degrees from point 1 to point 2."""
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    bearing = math.degrees(math.atan2(y, x))
    return (bearing + 360.0) % 360.0


def _bearing_cardinal(deg: float) -> str:
    dirs = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    idx = int((deg + 11.25) / 22.5) % 16
    return dirs[idx]


def _closest_boundary_point(lat: float, lon: float, geom: Any) -> tuple[float, float, float]:
    """
    Returns (distance_km, intercept_lat, intercept_lon) from (lat, lon)
    to the boundary of geom (Polygon, MultiPolygon, etc).
    """
    pt = Point(lon, lat)
    if geom.contains(pt):
        return 0.0, lat, lon

    # Use nearest_points on boundary or geometry
    try:
        p1, p2 = nearest_points(pt, geom.boundary if hasattr(geom, "boundary") and not geom.boundary.is_empty else geom)
        intercept_lon = p2.x
        intercept_lat = p2.y
        dist_km = _haversine_km(lat, lon, intercept_lat, intercept_lon)
        return dist_km, intercept_lat, intercept_lon
    except Exception:
        centroid = geom.centroid
        dist_km = _haversine_km(lat, lon, centroid.y, centroid.x)
        return dist_km, centroid.y, centroid.x


def generate_ecological_alerts(
    detection_id: str,
    external_id: str,
    latitude: float,
    longitude: float,
    confidence: float,
    drift_horizons: list[dict],  # list of {forecast_hour, mean_lat, mean_lon, uncertainty_geometry}
    object_class: str = "ghost_net",
    area_m2: float = 25.0,
) -> list[dict]:
    """
    Generates dynamic alerts for ecological zones near the debris or in its drift path.
    """
    try:
        all_layers = get_all_ecological_layers()
    except Exception as exc:
        logger.error("[ALERT_ENGINE] Failed to load ecological layers: %s", exc)
        return []

    alerts: list[dict] = []
    seen_keys: set[str] = set()

    # Calculate overall drift vector from initial position to earliest available horizon
    h24 = next((h for h in drift_horizons if h.get("forecast_hour") in (24, 48)), drift_horizons[0] if drift_horizons else None)
    drift_heading = 0.0
    drift_speed_knots = 0.4
    if h24:
        h_lat = h24.get("mean_lat", latitude)
        h_lon = h24.get("mean_lon", longitude)
        f_hour = max(1.0, float(h24.get("forecast_hour", 24)))
        d_km = _haversine_km(latitude, longitude, h_lat, h_lon)
        drift_speed_kmh = d_km / f_hour
        drift_speed_knots = drift_speed_kmh / 1.852
        drift_heading = _calculate_bearing_deg(latitude, longitude, h_lat, h_lon)

    # Debris type hazard score (0 to 20)
    gear_types = ["ghost_net", "abandoned_fishing_gear", "trawl_net", "monofilament_net", "fishing_net", "longline"]
    is_entanglement_gear = any(g in object_class.lower() for g in gear_types)
    debris_hazard_score = 20.0 if is_entanglement_gear else (12.0 if "plastic" in object_class.lower() else 8.0)
    if area_m2 and area_m2 > 100.0:
        debris_hazard_score = min(25.0, debris_hazard_score + 4.0)

    for feature in all_layers.get("features", []):
        props = feature.get("properties", {})
        zone_name = props.get("name", "Unknown Zone")
        feature_type = props.get("feature_type", "protected_area")
        habitat_kind = props.get("habitat_kind", feature_type)
        species = props.get("species", [])
        source = props.get("source", "GCRMN/OBIS/WDPA")
        source_url = props.get("source_url", "")

        try:
            zone_geom = shape(feature["geometry"])
        except Exception:
            continue

        # 1. Distance & intercept point
        dist_now, int_lat, int_lon = _closest_boundary_point(latitude, longitude, zone_geom)
        in_zone_now = dist_now == 0.0

        # 2. Check drift trajectory horizons
        closest_horizon = None
        min_drift_dist = dist_now
        for horizon in drift_horizons:
            h_lat = horizon.get("mean_lat", latitude)
            h_lon = horizon.get("mean_lon", longitude)
            h_dist, _, _ = _closest_boundary_point(h_lat, h_lon, zone_geom)
            if h_dist < min_drift_dist:
                min_drift_dist = h_dist
                closest_horizon = horizon

        # 3. Uncertainty cone overlap
        uncertainty_overlap = False
        for horizon in drift_horizons:
            try:
                unc_geom = shape(horizon.get("uncertainty_geometry", {}))
                if zone_geom.intersects(unc_geom):
                    uncertainty_overlap = True
                    break
            except Exception:
                pass

        # 4. Heading from debris to intercept boundary
        bearing_to_zone = _calculate_bearing_deg(latitude, longitude, int_lat, int_lon)
        angle_diff = abs(drift_heading - bearing_to_zone)
        if angle_diff > 180.0:
            angle_diff = 360.0 - angle_diff
        alignment_cos = math.cos(math.radians(angle_diff))

        # Skip if too far and not heading towards it
        min_effective_dist = min(dist_now, min_drift_dist)
        if min_effective_dist > _PROXIMITY_WARNING_KM and not uncertainty_overlap:
            continue

        # 5. Dynamic arrival ETA calculation
        if in_zone_now:
            est_hours = 0.0
        elif closest_horizon and min_drift_dist < 10.0:
            est_hours = float(closest_horizon.get("forecast_hour", 24))
        else:
            effective_speed_kmh = max(0.2, (drift_speed_knots * 1.852) * max(0.15, (alignment_cos + 1.0) / 2.0))
            est_hours = min_effective_dist / effective_speed_kmh

        # 6. Habitat sensitivity score (0 to 25)
        sensitivity_map = {
            "coral_reef": 25.0,
            "turtle_nesting": 25.0,
            "dugong_habitat": 23.0,
            "whale_corridor": 20.0,
            "dolphin_habitat": 20.0,
            "species_sanctuary": 20.0,
            "protected_area": 18.0,
            "shark_habitat": 17.0,
            "mangrove": 16.0,
        }
        habitat_score = sensitivity_map.get(habitat_kind, sensitivity_map.get(feature_type, 15.0))

        # 7. Proximity & ETA score (0 to 35)
        if in_zone_now:
            proximity_score = 35.0
        elif est_hours <= 12.0:
            proximity_score = 32.0
        elif est_hours <= 24.0:
            proximity_score = 26.0
        elif est_hours <= 48.0:
            proximity_score = 18.0
        elif est_hours <= 72.0:
            proximity_score = 12.0
        else:
            proximity_score = max(5.0, 10.0 - (min_effective_dist / 20.0))

        # 8. Velocity alignment bonus (0 to 15)
        alignment_score = max(0.0, alignment_cos * 15.0)

        # 9. Dynamic Threat Score (0 to 100)
        raw_threat = (proximity_score + alignment_score + debris_hazard_score + habitat_score)
        confidence_multiplier = 0.75 + (confidence * 0.25)
        threat_score = round(min(99.0, max(12.0, raw_threat * confidence_multiplier)), 1)

        # 10. Severity Classification
        if in_zone_now or uncertainty_overlap or threat_score >= 75.0 or est_hours <= 14.0:
            severity = "CRITICAL"
        elif threat_score >= 55.0 or est_hours <= 36.0:
            severity = "HIGH"
        elif threat_score >= 38.0 or min_effective_dist <= 50.0:
            severity = "MEDIUM"
        else:
            severity = "LOW"

        key = f"{detection_id}:{zone_name}:{feature_type}"
        if key in seen_keys:
            continue
        seen_keys.add(key)

        feature_label = _FEATURE_LABELS.get(habitat_kind, _FEATURE_LABELS.get(feature_type, "Ecological Reserve"))
        cardinal_drift = _bearing_cardinal(drift_heading)
        cardinal_target = _bearing_cardinal(bearing_to_zone)

        if in_zone_now:
            headline = f"🚨 Active Incursion: {feature_label} ({zone_name})"
            details = (
                f"Debris ({object_class.replace('_', ' ')}, {confidence:.0%} confidence) is active INSIDE {zone_name}. "
                f"Threat Index: {threat_score}/100. High mortality risk for: {', '.join(species) or 'endangered marine fauna'}."
            )
        elif uncertainty_overlap or est_hours <= 16.0:
            headline = f"⚠️ Critical Intercept Cone: {zone_name}"
            details = (
                f"Drift trajectory is actively intersecting {zone_name} in {est_hours:.1f}h. "
                f"Current drift heading: {drift_heading:.0f}° {cardinal_drift} at {drift_speed_knots:.1f} kts. "
                f"Threatened species: {', '.join(species) or 'vulnerable coral & marine life'}."
            )
        else:
            headline = f"🔶 Approaching {feature_label}: {zone_name}"
            details = (
                f"Debris is {min_effective_dist:.1f} km from boundary (bearing {bearing_to_zone:.0f}° {cardinal_target}, ETA ~{est_hours:.0f}h). "
                f"Drift vector: {drift_speed_knots:.1f} kts toward {cardinal_drift}. Species at risk: {', '.join(species) or 'local fauna'}."
            )

        impact_geometry = {"type": "Point", "coordinates": [round(int_lon, 4), round(int_lat, 4)]}
        origin_geometry = {"type": "Point", "coordinates": [round(longitude, 4), round(latitude, 4)]}

        source_citation = f"{source}"
        if source_url:
            source_citation += f" — {source_url}"

        alerts.append({
            "detection_id": detection_id,
            "external_id": external_id,
            "alert_type": habitat_kind or feature_type,
            "severity": severity,
            "status": "active",
            "headline": headline,
            "details": details,
            "region_name": zone_name,
            "feature_type": habitat_kind or feature_type,
            "species_at_risk": species,
            "distance_km": round(dist_now if in_zone_now else min_effective_dist, 2),
            "estimated_impact_hours": round(est_hours, 1),
            "impact_point_geometry": impact_geometry,
            "origin_geometry": origin_geometry,
            "threat_score": threat_score,
            "drift_heading_deg": round(drift_heading, 1),
            "drift_speed_knots": round(drift_speed_knots, 2),
            "threat_factors": {
                "debris_hazard_score": round(debris_hazard_score, 1),
                "habitat_vulnerability": round(habitat_score, 1),
                "proximity_score": round(proximity_score, 1),
                "vector_alignment_score": round(alignment_score, 1),
                "bearing_to_zone_deg": round(bearing_to_zone, 1),
                "bearing_cardinal": cardinal_target,
            },
            "recommended_action": _RECOMMENDED_ACTIONS.get(severity, ""),
            "source_citation": source_citation,
        })

    # Sort alerts by highest dynamic threat score
    alerts.sort(key=lambda a: a.get("threat_score", 0.0), reverse=True)
    logger.info(
        "[ALERT_ENGINE] detection=%s generated %d dynamic alerts (max threat: %.1f)",
        external_id,
        len(alerts),
        alerts[0]["threat_score"] if alerts else 0.0,
    )
    return alerts

