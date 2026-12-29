import React, { useEffect, useState } from "react";
import { AppDialog } from "../../core/AppDialog";
import { formatCalendarMonth, getTodayIstIso, getWeekdayShortLabels } from "../../core/dateFormat";
import { pickStrictStationLabel } from "../../core/langFilter";
import { translateUi } from "../../core/uiHelpers";
import { useSettingsStore } from "../settings/settingsStore";
import { schedulesApi, useSchedulesStore } from "./schedulesStore";

interface CityPickerDialogProps {
  open: boolean;
  onClose: () => void;
  onSelectStation: (stationId: string) => void;
}

export const CityPickerDialog: React.FC<CityPickerDialogProps> = ({ open, onClose, onSelectStation }) => {
  const stations = useSchedulesStore((s) => s.stations);
  const activeStationId = useSchedulesStore((s) => s.activeStationId);
  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const lang = useSettingsStore((s) => s.lang);

  return (
    <AppDialog id="city-picker-dialog" className="city-picker-dialog" open={open} onClose={onClose}>
      <div className="dialog-header">
        <h2>{translateUi(uiStrings, "select_station", lang, "Select Station")}</h2>
        <button id="city-picker-close" type="button" className="btn" onClick={onClose}>
          {translateUi(uiStrings, "close", lang, "Close")}
        </button>
      </div>
      <div id="station-picker" className="station-picker-grid" role="group" aria-label="Stations">
        {stations.map((st) => {
          const active = st.id === activeStationId;
          return (
            <button
              key={st.id}
              type="button"
              className={`btn station-btn${active ? " is-active" : ""}`}
              onClick={() => {
                onSelectStation(st.id);
                onClose();
              }}
            >
              {st.icon_svg && <img src={st.icon_svg} alt="" className="station-icon" />}
              <span>{pickStrictStationLabel(st, lang)}</span>
            </button>
          );
        })}
      </div>
    </AppDialog>
  );
};

interface DatePickerDialogProps {
  open: boolean;
  onClose: () => void;
}

export const DatePickerDialog: React.FC<DatePickerDialogProps> = ({ open, onClose }) => {
  const activeDate = useSchedulesStore((s) => s.activeDate);
  const getAvailableDates = useSchedulesStore((s) => s.getAvailableDates);
  const selectDate = useSchedulesStore((s) => s.selectDate);
  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const lang = useSettingsStore((s) => s.lang);

  const availableDates = getAvailableDates(false);
  const recordedSet = new Set(getAvailableDates(true));
  const availableSet = new Set(availableDates);
  const baseDate = activeDate || availableDates[0] || getTodayIstIso();
  const [viewYear, setViewYear] = useState(() => Number(baseDate.slice(0, 4)) || 2026);
  const [viewMonth, setViewMonth] = useState(() => Math.max(0, (Number(baseDate.slice(5, 7)) || 1) - 1));

  useEffect(() => {
    if (open && activeDate) {
      setViewYear(Number(activeDate.slice(0, 4)) || 2026);
      setViewMonth(Math.max(0, (Number(activeDate.slice(5, 7)) || 1) - 1));
    }
  }, [open, activeDate]);

  if (!open) return null;

  const firstDayOfWeek = new Date(Date.UTC(viewYear, viewMonth, 1)).getUTCDay();
  const daysInMonth = new Date(Date.UTC(viewYear, viewMonth + 1, 0)).getUTCDate();
  const weekdays = getWeekdayShortLabels(lang);

  const cells: Array<{ day: number | null; iso: string }> = [];
  for (let i = 0; i < firstDayOfWeek; i += 1) cells.push({ day: null, iso: `pad-${i}` });
  for (let d = 1; d <= daysInMonth; d += 1) {
    const iso = `${viewYear}-${String(viewMonth + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
    cells.push({ day: d, iso });
  }

  return (
    <AppDialog id="date-picker-dialog" className="date-picker-dialog" open={open} onClose={onClose}>
      <div className="dialog-header">
        <h2>{translateUi(uiStrings, "select_date", lang, "Select Date")}</h2>
        <div className="dialog-header-actions">
          <button
            type="button"
            className="btn date-picker-today-btn"
            onClick={() => {
              const today = getTodayIstIso();
              if (availableSet.has(today)) {
                selectDate(today);
                onClose();
              }
            }}
          >
            {translateUi(uiStrings, "today", lang, "Today")}
          </button>
          <button type="button" className="btn" onClick={onClose}>
            {translateUi(uiStrings, "close", lang, "Close")}
          </button>
        </div>
      </div>
      <div className="date-picker-nav">
        <button
          type="button"
          className="btn"
          aria-label="Previous month"
          onClick={() => {
            if (viewMonth === 0) {
              setViewYear((y) => y - 1);
              setViewMonth(11);
            } else setViewMonth((m) => m - 1);
          }}
        >
          ‹
        </button>
        <span className="date-picker-month-label">{formatCalendarMonth(viewYear, viewMonth, lang)}</span>
        <button
          type="button"
          className="btn"
          aria-label="Next month"
          onClick={() => {
            if (viewMonth === 11) {
              setViewYear((y) => y + 1);
              setViewMonth(0);
            } else setViewMonth((m) => m + 1);
          }}
        >
          ›
        </button>
      </div>
      <div className="date-picker-weekdays" aria-hidden="true">
        {weekdays.map((w) => (
          <span key={w}>{w}</span>
        ))}
      </div>
      <div className="date-picker-grid" role="grid">
        {cells.map((c) => {
          if (c.day === null) return <span key={c.iso} className="date-cell-empty" />;
          const isAvail = availableSet.has(c.iso);
          const hasRec = recordedSet.has(c.iso);
          const isSelected = c.iso === activeDate;
          return (
            <button
              key={c.iso}
              type="button"
              disabled={!isAvail}
              className={`date-cell${isSelected ? " is-selected" : ""}${hasRec ? " has-recording" : ""}`}
              onClick={() => {
                selectDate(c.iso);
                onClose();
              }}
            >
              {c.day}
            </button>
          );
        })}
      </div>
    </AppDialog>
  );
};

interface TranscriptsDialogProps {
  open: boolean;
  onClose: () => void;
}

interface TranscriptBulletinItem {
  station_id: string;
  date?: string | null;
  name: string;
  variants: Record<string, string>;
}

const VARIANT_LABELS: Record<string, string> = {
  clean_kn: "Clean Kannada",
  en: "English",
  raw_kn: "Raw Kannada",
  rom: "Romanized",
};

const VARIANT_ORDER = ["clean_kn", "en", "raw_kn", "rom"];

function pickDefaultVariant(variants: Record<string, string>): string {
  for (const key of VARIANT_ORDER) {
    if (variants[key]) return key;
  }
  return Object.keys(variants)[0] || "";
}

export const TranscriptsDialog: React.FC<TranscriptsDialogProps> = ({ open, onClose }) => {
  const activeStationId = useSchedulesStore((s) => s.activeStationId);
  const [bulletins, setBulletins] = useState<TranscriptBulletinItem[]>([]);
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [selectedVariant, setSelectedVariant] = useState("");
  const [text, setText] = useState("");
  const [status, setStatus] = useState("");

  useEffect(() => {
    if (!open || !activeStationId) return;
    let cancelled = false;
    setStatus("Loading transcripts…");
    setBulletins([]);
    setSelectedIndex(0);
    setSelectedVariant("");
    setText("");
    schedulesApi
      .listTranscripts(activeStationId)
      .then((resp) => {
        if (cancelled) return;
        const rawList = Array.isArray(resp.transcripts) ? resp.transcripts : [];
        const parsed: TranscriptBulletinItem[] = rawList
          .map((item) => {
            if (typeof item === "string") {
              return { station_id: activeStationId, name: item, variants: { clean_kn: item } };
            }
            const obj = item as Partial<TranscriptBulletinItem> & { source?: string };
            const variants =
              obj.variants && typeof obj.variants === "object"
                ? Object.fromEntries(
                    Object.entries(obj.variants).filter(([, val]) => typeof val === "string" && val.trim()),
                  )
                : obj.source
                  ? { clean_kn: String(obj.source) }
                  : {};
            return {
              station_id: String(obj.station_id || activeStationId),
              date: obj.date ?? null,
              name: String(obj.name || Object.values(variants)[0] || ""),
              variants,
            };
          })
          .filter((b) => Object.keys(b.variants).length > 0);

        setBulletins(parsed);
        if (parsed.length > 0) {
          setSelectedIndex(0);
          setSelectedVariant(pickDefaultVariant(parsed[0].variants));
          setStatus("");
        } else {
          setStatus("No transcripts available.");
        }
      })
      .catch((err) => {
        if (cancelled) return;
        setStatus(err instanceof Error && err.message ? err.message : "Failed to load transcripts.");
      });
    return () => {
      cancelled = true;
    };
  }, [open, activeStationId]);

  const activeBulletin = bulletins[selectedIndex];
  const availableVariants = activeBulletin
    ? [
        ...VARIANT_ORDER.filter((k) => Boolean(activeBulletin.variants[k])),
        ...Object.keys(activeBulletin.variants).filter((k) => !VARIANT_ORDER.includes(k)),
      ]
    : [];
  const activeFilename =
    activeBulletin && selectedVariant
      ? activeBulletin.variants[selectedVariant] || activeBulletin.variants[pickDefaultVariant(activeBulletin.variants)]
      : "";

  useEffect(() => {
    if (!open || !activeStationId || !activeFilename) return;
    let cancelled = false;
    setStatus("Loading transcript…");
    schedulesApi
      .getTranscript(activeStationId, activeFilename)
      .then((resp) => {
        if (cancelled) return;
        setText(String(resp.text || resp.content || ""));
        setStatus("");
      })
      .catch((err) => {
        if (cancelled) return;
        setText("");
        setStatus(err instanceof Error && err.message ? err.message : "Failed to fetch transcript.");
      });
    return () => {
      cancelled = true;
    };
  }, [open, activeStationId, activeFilename]);

  return (
    <AppDialog id="transcripts-dialog" className="app-dialog-wide" open={open} onClose={onClose}>
      <div className="dialog-header">
        <h2>Schedule Transcripts</h2>
        <button type="button" className="btn" onClick={onClose}>
          Close
        </button>
      </div>
      <div className="transcript-controls">
        <select
          className="control"
          aria-label="Select bulletin"
          value={String(selectedIndex)}
          disabled={bulletins.length === 0}
          onChange={(e) => {
            const idx = Number(e.target.value);
            setSelectedIndex(idx);
            const next = bulletins[idx];
            if (next && !next.variants[selectedVariant]) {
              setSelectedVariant(pickDefaultVariant(next.variants));
            }
          }}
        >
          {bulletins.map((b, idx) => (
            <option key={`${b.station_id}-${b.name}-${idx}`} value={String(idx)}>
              {b.date ? `${b.date} · ${b.name}` : b.name}
            </option>
          ))}
        </select>
        {availableVariants.length > 0 && (
          <select
            className="control"
            aria-label="Select transcript variant"
            value={selectedVariant}
            onChange={(e) => setSelectedVariant(e.target.value)}
          >
            {availableVariants.map((v) => (
              <option key={v} value={v}>
                {VARIANT_LABELS[v] || v}
              </option>
            ))}
          </select>
        )}
      </div>
      {status && <p role="status">{status}</p>}
      <pre className="transcript-text-container">{text}</pre>
    </AppDialog>
  );
};
