"""
Ecological Alerts API — returns marine-life alerts triggered by detection proximity to
coral reefs, marine protected areas, turtle/whale/dolphin habitats.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.alert import EcologicalAlert
from app.models.detection import Detection

logger = logging.getLogger("ghostnet.api.alerts")

router = APIRouter(prefix="/api/v1/alerts", tags=["ecological-alerts"])


@router.get("")
def list_alerts(
    status: str | None = None,
    severity: str | None = None,
    detection_id: str | None = None,
    limit: int = 100,
    db: Session = Depends(get_db),
) -> dict:
    """List all ecological alerts, optionally filtered."""
    query = db.query(EcologicalAlert)
    if status:
        query = query.filter(EcologicalAlert.status == status)
    if severity:
        query = query.filter(EcologicalAlert.severity == severity)
    if detection_id:
        # Allow external_id or internal detection id
        det = (
            db.query(Detection)
            .filter((Detection.id == detection_id) | (Detection.external_id == detection_id))
            .one_or_none()
        )
        if det:
            query = query.filter(EcologicalAlert.detection_id == det.id)
    alerts = query.order_by(EcologicalAlert.created_at.desc()).limit(limit).all()
    return {
        "total": len(alerts),
        "alerts": [a.to_dict() for a in alerts],
    }


@router.get("/active")
def get_active_alerts(db: Session = Depends(get_db)) -> dict:
    """Return only active (unacknowledged) alerts, sorted by severity."""
    severity_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    alerts = (
        db.query(EcologicalAlert)
        .filter(EcologicalAlert.status == "active")
        .all()
    )
    alerts.sort(key=lambda a: severity_order.get(a.severity, 99))
    return {
        "total_active": len(alerts),
        "critical": sum(1 for a in alerts if a.severity == "CRITICAL"),
        "high": sum(1 for a in alerts if a.severity == "HIGH"),
        "alerts": [a.to_dict() for a in alerts],
    }




@router.get("/summary")
def get_alerts_summary(db: Session = Depends(get_db)) -> dict:
    """Return aggregated real-time ecological threat metrics."""
    alerts = (
        db.query(EcologicalAlert)
        .filter(EcologicalAlert.status.in_(["active", "acknowledged"]))
        .all()
    )
    if not alerts:
        return {
            "total_active": 0,
            "critical": 0,
            "high": 0,
            "medium": 0,
            "low": 0,
            "avg_threat_score": 0.0,
            "max_threat_score": 0.0,
            "fastest_eta_hours": 0.0,
            "species_at_risk": [],
            "top_threats": [],
        }

    scores = [a.threat_score or 0.0 for a in alerts]
    etas = [a.estimated_impact_hours for a in alerts if a.estimated_impact_hours is not None]
    all_species = sorted(list({s for a in alerts for s in (a.species_at_risk or [])}))

    # Sort descending by threat score
    sorted_alerts = sorted(alerts, key=lambda a: a.threat_score or 0.0, reverse=True)

    return {
        "total_active": len(alerts),
        "critical": sum(1 for a in alerts if a.severity == "CRITICAL"),
        "high": sum(1 for a in alerts if a.severity == "HIGH"),
        "medium": sum(1 for a in alerts if a.severity == "MEDIUM"),
        "low": sum(1 for a in alerts if a.severity == "LOW"),
        "avg_threat_score": round(sum(scores) / len(scores), 1) if scores else 0.0,
        "max_threat_score": round(max(scores), 1) if scores else 0.0,
        "fastest_eta_hours": round(min(etas), 1) if etas else 0.0,
        "species_at_risk": all_species,
        "top_threats": [a.to_dict() for a in sorted_alerts[:5]],
    }


@router.post("/recalculate")
def recalculate_dynamic_threats(db: Session = Depends(get_db)) -> dict:
    """
    Dynamically re-evaluates all active detections against updated ocean currents
    and ecological layers, generating fresh threat scores, headings, and intercept vectors.
    """
    from app.drift.schemas import DriftRequest
    from app.drift.trajectory import forecast_drift
    from app.geospatial.alert_engine import generate_ecological_alerts
    from app.config import get_settings

    from app.models.other import Trajectory

    settings = get_settings()
    detections = db.query(Detection).all()
    total_recalculated = 0
    total_alerts_generated = 0

    for det in detections:
        try:
            traj_rows = db.query(Trajectory).filter(Trajectory.detection_id == det.id).all()
            if traj_rows:
                drift_horizons = [
                    {
                        "forecast_hour": t.forecast_hour,
                        "mean_lat": t.position_geometry.get("coordinates", [det.longitude, det.latitude])[1] if isinstance(t.position_geometry, dict) else det.latitude,
                        "mean_lon": t.position_geometry.get("coordinates", [det.longitude, det.latitude])[0] if isinstance(t.position_geometry, dict) else det.longitude,
                        "uncertainty_geometry": t.uncertainty_geometry or {},
                    }
                    for t in traj_rows
                ]
            else:
                drift_request = DriftRequest(
                    detection_id=det.external_id,
                    latitude=det.latitude,
                    longitude=det.longitude,
                    start_time=det.timestamp,
                    ocean_data_provider=settings.OCEAN_DATA_PROVIDER,
                )
                drift_result = forecast_drift(drift_request)
                drift_horizons = [
                    {
                        "forecast_hour": h.forecast_hour,
                        "mean_lat": h.mean_latitude,
                        "mean_lon": h.mean_longitude,
                        "uncertainty_geometry": h.uncertainty_geometry,
                    }
                    for h in drift_result.horizons
                ]


            alert_records = generate_ecological_alerts(
                detection_id=det.id,
                external_id=det.external_id,
                latitude=det.latitude,
                longitude=det.longitude,
                confidence=det.confidence,
                drift_horizons=drift_horizons,
                object_class=det.object_class or "ghost_net",
                area_m2=det.area_m2 or 25.0,
            )

            # Preserve resolved or acknowledged statuses where applicable
            existing_statuses = {
                a.region_name: a.status
                for a in db.query(EcologicalAlert).filter(EcologicalAlert.detection_id == det.id).all()
            }

            db.query(EcologicalAlert).filter(EcologicalAlert.detection_id == det.id).delete()
            for a in alert_records:
                status = existing_statuses.get(a["region_name"], "active")
                db.add(EcologicalAlert(
                    detection_id=a["detection_id"],
                    external_id=a["external_id"],
                    alert_type=a["alert_type"],
                    severity=a["severity"],
                    status=status,
                    headline=a["headline"],
                    details=a["details"],
                    region_name=a["region_name"],
                    feature_type=a["feature_type"],
                    species_at_risk=a["species_at_risk"],
                    distance_km=a["distance_km"],
                    estimated_impact_hours=a["estimated_impact_hours"],
                    impact_point_geometry=a["impact_point_geometry"],
                    origin_geometry=a.get("origin_geometry", {}),
                    threat_score=a.get("threat_score", 0.0),
                    drift_heading_deg=a.get("drift_heading_deg", 0.0),
                    drift_speed_knots=a.get("drift_speed_knots", 0.0),
                    threat_factors=a.get("threat_factors", {}),
                    recommended_action=a["recommended_action"],
                    source_citation=a["source_citation"],
                ))
                total_alerts_generated += 1

            total_recalculated += 1
        except Exception as exc:
            logger.warning("[ALERTS_API] Recalculate failed for %s: %s", det.external_id, exc)

    db.commit()

    active_alerts = (
        db.query(EcologicalAlert)
        .filter(EcologicalAlert.status.in_(["active", "acknowledged"]))
        .all()
    )

    return {
        "status": "success",
        "detections_processed": total_recalculated,
        "alerts_generated": total_alerts_generated,
        "active_alerts_count": len(active_alerts),
        "critical_count": sum(1 for a in active_alerts if a.severity == "CRITICAL"),
        "high_count": sum(1 for a in active_alerts if a.severity == "HIGH"),
    }


@router.get("/map/geojson")
def alerts_geojson(db: Session = Depends(get_db)) -> dict:
    """GeoJSON FeatureCollection of active alert impact points with dynamic threat metadata."""
    alerts = (
        db.query(EcologicalAlert)
        .filter(EcologicalAlert.status.in_(["active", "acknowledged"]))
        .all()
    )
    features = []
    for a in alerts:
        if a.impact_point_geometry:
            features.append({
                "type": "Feature",
                "geometry": a.impact_point_geometry,
                "properties": {
                    "id": a.id,
                    "alert_type": a.alert_type,
                    "severity": a.severity,
                    "status": a.status,
                    "headline": a.headline,
                    "region_name": a.region_name,
                    "feature_type": a.feature_type,
                    "species_at_risk": a.species_at_risk or [],
                    "distance_km": a.distance_km,
                    "estimated_impact_hours": a.estimated_impact_hours,
                    "threat_score": a.threat_score or 0.0,
                    "drift_heading_deg": a.drift_heading_deg or 0.0,
                    "drift_speed_knots": a.drift_speed_knots or 0.0,
                    "origin_geometry": a.origin_geometry or {},
                    "detection_id": a.external_id,
                    "recommended_action": a.recommended_action,
                },
            })
    return {"type": "FeatureCollection", "features": features}


@router.get("/map/vectors-geojson")
def alerts_vectors_geojson(db: Session = Depends(get_db)) -> dict:
    """
    GeoJSON LineStrings from debris origins to ecological collision intercepts.
    Used for drawing dynamic glowing intercept lines across the ocean on the map.
    """
    alerts = (
        db.query(EcologicalAlert)
        .filter(EcologicalAlert.status.in_(["active", "acknowledged"]))
        .all()
    )
    features = []
    for a in alerts:
        orig = a.origin_geometry
        dest = a.impact_point_geometry
        if orig and dest and "coordinates" in orig and "coordinates" in dest:
            orig_coords = orig["coordinates"]
            dest_coords = dest["coordinates"]
            if orig_coords != dest_coords:
                features.append({
                    "type": "Feature",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [orig_coords, dest_coords],
                    },
                    "properties": {
                        "alert_id": a.id,
                        "detection_id": a.external_id,
                        "region_name": a.region_name,
                        "severity": a.severity,
                        "threat_score": a.threat_score or 0.0,
                        "drift_heading_deg": a.drift_heading_deg or 0.0,
                        "drift_speed_knots": a.drift_speed_knots or 0.0,
                        "eta_hours": a.estimated_impact_hours,
                    },
                })
    return {"type": "FeatureCollection", "features": features}


@router.get("/{alert_id}")
def get_alert(alert_id: str, db: Session = Depends(get_db)) -> dict:
    alert = db.query(EcologicalAlert).filter(EcologicalAlert.id == alert_id).one_or_none()
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    return alert.to_dict()


@router.post("/{alert_id}/acknowledge")
def acknowledge_alert(alert_id: str, db: Session = Depends(get_db)) -> dict:
    alert = db.query(EcologicalAlert).filter(EcologicalAlert.id == alert_id).one_or_none()
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    alert.status = "acknowledged"
    db.commit()
    return {"id": alert_id, "status": "acknowledged"}


@router.post("/{alert_id}/resolve")
def resolve_alert(alert_id: str, db: Session = Depends(get_db)) -> dict:
    alert = db.query(EcologicalAlert).filter(EcologicalAlert.id == alert_id).one_or_none()
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    alert.status = "resolved"
    db.commit()
    return {"id": alert_id, "status": "resolved"}


