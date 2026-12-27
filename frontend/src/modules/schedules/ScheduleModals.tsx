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

interface TimePickerDialogProps {
  open: boolean;
  onClose: () => void;
}

export const TimePickerDialog: React.FC<TimePickerDialogProps> = ({ open, onClose }) => {
  const setTimeFilter = useSchedulesStore((s) => s.setTimeFilter);
  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const lang = useSettingsStore((s) => s.lang);
  const [start, setStart] = useState("06:00");
  const [end, setEnd] = useState("12:00");

  const presets = [
    { label: translateUi(uiStrings, "all_times", lang, "All times"), start: "", end: "" },
    { label: translateUi(uiStrings, "time_morning", lang, "Morning"), start: "05:00", end: "11:59" },
    { label: translateUi(uiStrings, "time_afternoon", lang, "Afternoon"), start: "12:00", end: "16:59" },
    { label: translateUi(uiStrings, "time_evening", lang, "Evening"), start: "17:00", end: "20:59" },
    { label: translateUi(uiStrings, "time_night", lang, "Night"), start: "21:00", end: "23:59" },
  ];

  return (
    <AppDialog id="time-picker-dialog" className="time-picker-dialog" open={open} onClose={onClose}>
      <div className="dialog-header">
        <h2>{translateUi(uiStrings, "select_time", lang, "Select Time")}</h2>
        <button type="button" className="btn" onClick={onClose}>
          {translateUi(uiStrings, "close", lang, "Close")}
        </button>
      </div>
      <div className="time-picker-presets">
        {presets.map((p) => (
          <button
            key={p.label}
            type="button"
            className="time-preset-btn"
            onClick={() => {
              setTimeFilter(p.start ? { label: p.label, start: p.start, end: p.end, allStations: false } : null);
              onClose();
            }}
          >
            {p.label}
          </button>
        ))}
      </div>
      <div className="time-picker-section time-picker-range-section">
        <h3 className="time-picker-section-title">{translateUi(uiStrings, "custom_range", lang, "Custom Range")}</h3>
        <div className="time-range-controls">
          <input type="time" className="control" value={start} onChange={(e) => setStart(e.target.value)} />
          <span>–</span>
          <input type="time" className="control" value={end} onChange={(e) => setEnd(e.target.value)} />
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => {
              setTimeFilter({ label: `${start}–${end}`, start, end, allStations: false });
              onClose();
            }}
          >
            {translateUi(uiStrings, "apply", lang, "Apply")}
          </button>
        </div>
      </div>
    </AppDialog>
  );
};

interface TranscriptsDialogProps {
  open: boolean;
  onClose: () => void;
}

export const TranscriptsDialog: React.FC<TranscriptsDialogProps> = ({ open, onClose }) => {
  const activeStationId = useSchedulesStore((s) => s.activeStationId);
  const [sources, setSources] = useState<string[]>([]);
  const [selectedSource, setSelectedSource] = useState("");
  const [text, setText] = useState("");
  const [status, setStatus] = useState("");

  useEffect(() => {
    if (!open || !activeStationId) return;
    setStatus("Loading transcripts…");
    schedulesApi
      .listTranscripts(activeStationId)
      .then((resp) => {
        const list = Array.isArray(resp.transcripts)
          ? (resp.transcripts as Array<{ source?: string } | string>).map((t) =>
              typeof t === "string" ? t : String(t.source || ""),
            )
          : [];
        setSources(list.filter(Boolean));
        if (list[0]) setSelectedSource(list[0]);
        setStatus(list.length ? "" : "No transcripts available.");
      })
      .catch(() => setStatus("Failed to load transcripts."));
  }, [open, activeStationId]);

  useEffect(() => {
    if (!open || !activeStationId || !selectedSource) return;
    schedulesApi
      .getTranscript(activeStationId, selectedSource)
      .then((resp) => setText(String(resp.text || resp.content || JSON.stringify(resp, null, 2))))
      .catch(() => setText("Failed to fetch transcript."));
  }, [open, activeStationId, selectedSource]);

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
          value={selectedSource}
          onChange={(e) => setSelectedSource(e.target.value)}
        >
          {sources.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
      </div>
      {status && <p role="status">{status}</p>}
      <pre className="transcript-text-container">{text}</pre>
    </AppDialog>
  );
};
