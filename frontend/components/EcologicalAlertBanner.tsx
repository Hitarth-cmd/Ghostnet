"use client";

import { useEffect, useState } from "react";
import type { EcologicalAlert } from "@/types";

interface EcologicalAlertBannerProps {
  alerts: EcologicalAlert[];
  onSelectAlert: (externalId: string) => void;
  onOpenResponderPortal: () => void;
  onRecalculate?: () => Promise<void>;
  theme?: "light" | "dark";
}

export default function EcologicalAlertBanner({
  alerts,
  onSelectAlert,
  onOpenResponderPortal,
  onRecalculate,
  theme = "light",
}: EcologicalAlertBannerProps) {
  const isLight = theme === "light";
  const [currentIndex, setCurrentIndex] = useState(0);
  const [recalculating, setRecalculating] = useState(false);
  const [showDrawer, setShowDrawer] = useState(false);

  const activeAlerts = alerts.filter(
    (a) => a.status === "active" && (a.severity === "CRITICAL" || a.severity === "HIGH")
  );

  // Auto-rotate ticker if multiple alerts exist and drawer is closed
  useEffect(() => {
    if (activeAlerts.length <= 1 || showDrawer) return;
    const timer = setInterval(() => {
      setCurrentIndex((prev) => (prev + 1) % activeAlerts.length);
    }, 6000);
    return () => clearInterval(timer);
  }, [activeAlerts.length, showDrawer]);

  if (activeAlerts.length === 0) return null;

  const current = activeAlerts[currentIndex % activeAlerts.length];

  async function handleRecalculateClick() {
    if (!onRecalculate || recalculating) return;
    setRecalculating(true);
    try {
      await onRecalculate();
    } finally {
      setRecalculating(false);
    }
  }

  return (
    <div className="relative mx-auto w-full max-w-2xl px-2">
      {/* Ticker Bar */}
      <div
        className={`relative flex items-center justify-between rounded-xl border px-3 py-2 text-xs shadow-2xl backdrop-blur-md transition-colors ${
          isLight
            ? "border-rose-300/90 bg-white/95 text-slate-800 shadow-rose-900/10"
            : "border-rose-500/40 bg-slate-950/95 text-slate-200"
        }`}
      >
        <div className="flex items-center gap-2.5 overflow-hidden">
          <span className="relative flex h-3 w-3 shrink-0">
            <span className="live-ping absolute inline-flex h-full w-full rounded-full bg-rose-400 opacity-75" />
            <span className="relative inline-flex h-3 w-3 rounded-full bg-rose-500" />
          </span>

          {/* Dynamic Threat Score Badge */}
          <span
            className={`shrink-0 rounded px-1.5 py-0.5 text-[9px] font-extrabold tracking-wider ${
              current.severity === "CRITICAL"
                ? "bg-rose-600 text-white shadow-sm"
                : "bg-orange-500 text-white shadow-sm"
            }`}
          >
            {current.threat_score ? `${current.threat_score.toFixed(0)}/100 ` : ""}{current.severity} THREAT
          </span>

          <div className={`truncate cursor-pointer ${isLight ? "text-slate-800" : "text-slate-200"}`} onClick={() => setShowDrawer(!showDrawer)}>
            <strong className={isLight ? "text-slate-900" : "text-slate-100"}>{current.region_name}:</strong>{" "}
            <span>{current.headline.replace(/^[⚠️🚨🔶]\s*/, "")}</span>
            <span className={`ml-2 text-[11px] font-mono ${isLight ? "text-rose-700 font-semibold" : "text-rose-300"}`}>
              {current.drift_speed_knots ? `(${current.drift_speed_knots.toFixed(1)} kts @ ${current.drift_heading_deg?.toFixed(0)}°, ` : "("}
              ETA {current.estimated_impact_hours.toFixed(1)}h)
            </span>
          </div>
        </div>

        <div className="ml-3 flex shrink-0 items-center gap-1.5">
          {onRecalculate && (
            <button
              onClick={handleRecalculateClick}
              disabled={recalculating}
              title="Dynamically recalculate threats using real-time hydrodynamics"
              className={`rounded-lg border px-2 py-1 text-[11px] font-medium transition ${
                recalculating ? "opacity-50 cursor-wait" : ""
              } ${
                isLight
                  ? "border-slate-300 bg-slate-100 text-slate-700 hover:bg-slate-200"
                  : "border-slate-700 bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              {recalculating ? "⟳ Calc…" : "⚡ Recalc"}
            </button>
          )}

          <button
            onClick={() => onSelectAlert(current.external_id)}
            className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
              isLight
                ? "border-rose-300 bg-rose-50 text-rose-700 hover:bg-rose-100"
                : "border-rose-500/40 bg-rose-500/10 text-rose-300 hover:bg-rose-500/20"
            }`}
          >
            Locate ↗
          </button>

          <button
            onClick={onOpenResponderPortal}
            className="rounded-lg bg-sky-600 px-2.5 py-1 text-[11px] font-semibold text-white transition hover:bg-sky-500 shadow-sm"
          >
            Intervene
          </button>

          <button
            onClick={() => setShowDrawer(!showDrawer)}
            title="Toggle Threat Details"
            className={`rounded p-1 text-[11px] ${isLight ? "text-slate-500 hover:text-slate-800" : "text-slate-400 hover:text-slate-200"}`}
          >
            {showDrawer ? "▲" : "▼"}
          </button>

          {activeAlerts.length > 1 && (
            <span className={`text-[10px] font-mono ${isLight ? "text-slate-500" : "text-slate-500"}`}>
              {currentIndex + 1}/{activeAlerts.length}
            </span>
          )}
        </div>
      </div>

      {/* Expanded Interactive Threat Details Drawer */}
      {showDrawer && (
        <div
          className={`mt-1.5 rounded-xl border p-3.5 text-xs shadow-xl backdrop-blur-lg animate-in fade-in slide-in-from-top-2 duration-200 ${
            isLight
              ? "border-rose-200 bg-white/98 text-slate-800"
              : "border-rose-500/30 bg-slate-950/98 text-slate-200"
          }`}
        >
          <div className="flex items-start justify-between border-b pb-2 mb-2">
            <div>
              <div className="text-[10px] font-bold uppercase tracking-wider text-rose-500">
                Live Ecological Threat Intercept Analysis
              </div>
              <div className="font-bold text-sm text-slate-900 dark:text-slate-100 mt-0.5">
                Target Ecosystem: {current.region_name} ({current.feature_type.replace("_", " ")})
              </div>
            </div>
            <div className="text-right">
              <span className="text-xs font-mono font-bold text-rose-600 dark:text-rose-400">
                Threat Index: {current.threat_score?.toFixed(1) || "N/A"}/100
              </span>
              <div className="text-[10px] text-slate-500">
                Arrival ETA: ~{current.estimated_impact_hours.toFixed(1)} hrs
              </div>
            </div>
          </div>

          <div className="grid grid-cols-3 gap-2 py-1 text-[11px]">
            <div className={`p-2 rounded-lg border ${isLight ? "bg-slate-50 border-slate-200" : "bg-slate-900/60 border-slate-800"}`}>
              <div className="text-[10px] uppercase text-slate-500 font-semibold">Collision Perimeter</div>
              <div className="font-bold mt-0.5 text-slate-800 dark:text-slate-200">{current.distance_km.toFixed(1)} km away</div>
            </div>
            <div className={`p-2 rounded-lg border ${isLight ? "bg-slate-50 border-slate-200" : "bg-slate-900/60 border-slate-800"}`}>
              <div className="text-[10px] uppercase text-slate-500 font-semibold">Drift Hydrodynamics</div>
              <div className="font-bold mt-0.5 text-slate-800 dark:text-slate-200">
                {current.drift_speed_knots?.toFixed(2) || "0.4"} kts @ {current.drift_heading_deg?.toFixed(0) || "0"}°
              </div>
            </div>
            <div className={`p-2 rounded-lg border ${isLight ? "bg-slate-50 border-slate-200" : "bg-slate-900/60 border-slate-800"}`}>
              <div className="text-[10px] uppercase text-slate-500 font-semibold">Action Priority</div>
              <div className="font-bold mt-0.5 text-rose-600 dark:text-rose-400">{current.severity} Response</div>
            </div>
          </div>

          {current.species_at_risk && current.species_at_risk.length > 0 && (
            <div className="mt-2 text-[11px]">
              <span className="font-semibold text-rose-600 dark:text-rose-400">Vulnerable Megafauna & Corals: </span>
              <span className="text-slate-700 dark:text-slate-300">{current.species_at_risk.join(", ")}</span>
            </div>
          )}

          <div className="mt-2 text-[11px] rounded bg-rose-500/10 p-2 text-rose-700 dark:text-rose-300 border border-rose-500/20">
            <strong>Mandatory Protocol:</strong> {current.recommended_action}
          </div>
        </div>
      )}
    </div>
  );
}

