"""HTTP API calls for the schedules CLI module."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from app.cli.core import CliApiError, TarangaApiClient


class SchedulesCliApi:
    """Routes schedules CLI requests through TarangaApiClient."""

    def __init__(self, client: TarangaApiClient) -> None:
        self._client = client

    def get_stations(self) -> dict[str, Any]:
        return self._client.get("/data/stations.json")

    def get_station_schedule(self, station_id: str) -> dict[str, Any]:
        return self._client.get(f"/data/{station_id}.json")

    def get_program_catalog(self) -> dict[str, Any]:
        return self._client.get("/api/program-catalog")

    def list_transcripts(self, station_id: str | None = None) -> dict[str, Any]:
        params = {"station_id": station_id} if station_id else None
        return self._client.get("/api/schedule-transcripts", params=params)

    def get_transcript(self, station_id: str, source: str) -> dict[str, Any]:
        return self._client.get(
            "/api/schedule-transcript",
            params={"station_id": station_id, "source": source},
        )

    def search_schedules(
        self,
        query: str,
        *,
        station_id: str | None = None,
        recorded_only: bool = True,
        limit: int = 50,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "q": query,
            "recorded_only": "true" if recorded_only else "false",
            "limit": limit,
        }
        if station_id:
            params["station_id"] = station_id
        return self._client.get("/api/schedules/search", params=params)

    def build_deep_link(
        self,
        station_id: str,
        *,
        date_str: str | None = None,
        time_str: str | None = None,
    ) -> dict[str, Any]:
        schedule = self.get_station_schedule(station_id)
        days = schedule.get("days") or schedule.get("schedule") or {}
        resolved_date = date_str or (sorted(days.keys(), reverse=True)[0] if days else "")
        slot_title = ""
        has_recording = False
        if resolved_date and resolved_date not in days:
            raise CliApiError(f"Date {resolved_date!r} not found for station {station_id!r}")
        if resolved_date and time_str:
            entry = days.get(resolved_date)
            slots = entry.get("slots", []) if isinstance(entry, dict) else (entry or [])
            matched = next((s for s in slots if s.get("time") == time_str), None)
            if not matched:
                raise CliApiError(
                    f"Slot {time_str!r} not found on {resolved_date} for station {station_id!r}"
                )
            prog = matched.get("program")
            if isinstance(prog, dict):
                slot_title = prog.get("kn") or prog.get("en") or ""
            else:
                slot_title = str(prog or "")
            has_recording = bool(matched.get("archive_files") or matched.get("recordings"))

        query_params: dict[str, str] = {"station": station_id}
        if resolved_date:
            query_params["date"] = resolved_date
        if time_str:
            query_params["time"] = time_str
        url = f"{self._client.base_url}/?{urlencode(query_params)}"
        return {
            "station_id": station_id,
            "date": resolved_date,
            "time": time_str or "",
            "title": slot_title,
            "has_recording": has_recording,
            "url": url,
        }

    def get_on_now(
        self,
        *,
        date_str: str | None = None,
        time_str: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, str] = {}
        if date_str:
            params["date"] = date_str
        if time_str:
            params["time"] = time_str
        return self._client.get("/api/schedules/on-now", params=params or None)

    def run_archive_maintenance(
        self,
        *,
        station_id: str | None = None,
        date_str: str | None = None,
        cleanup: bool = True,
        combine: bool = True,
        tag: bool = True,
        dry_run: bool = True,
        force_tag: bool = False,
        limit: int | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "cleanup": str(cleanup).lower(),
            "combine": str(combine).lower(),
            "tag": str(tag).lower(),
            "dry_run": str(dry_run).lower(),
            "force_tag": str(force_tag).lower(),
        }
        if station_id:
            params["station_id"] = station_id
        if date_str:
            params["date"] = date_str
        if limit is not None:
            params["limit"] = limit
        return self._client.post("/api/schedules/archive-maintenance", params=params)

    def search_transcripts(
        self,
        query: str,
        *,
        station_id: str | None = None,
        lang: str = "all",
        recorded_only: bool = False,
        limit: int = 30,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "q": query,
            "lang": lang,
            "recorded_only": str(bool(recorded_only)).lower(),
            "limit": limit,
        }
        if station_id:
            params["station_id"] = station_id
        return self._client.get("/api/schedules/transcript-search", params=params)

    def reindex_transcripts(self) -> dict[str, Any]:
        return self._client.post("/api/schedules/transcript-search/reindex")

    def resolve_slot(
        self,
        station_id: str,
        *,
        date_str: str,
        time_str: str,
    ) -> dict[str, Any]:
        return self._client.get(
            "/api/schedules/resolve-slot",
            params={"station_id": station_id, "date": date_str, "time": time_str},
        )
