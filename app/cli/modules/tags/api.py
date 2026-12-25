"""HTTP API calls for the tags CLI module."""

from __future__ import annotations

from typing import Any

from app.cli.core import TarangaApiClient


class TagsCliApi:
    """Thin HTTP wrapper over `/api/tags*`, `/api/tag-rules*`, and `/api/tag-exclusions*`."""

    def __init__(self, client: TarangaApiClient) -> None:
        self._client = client

    def list_tags(self) -> dict[str, Any]:
        return self._client.get("/api/tags")

    def list_programs(self, *, tag: str = "") -> dict[str, Any]:
        params = {"tag": tag} if tag else None
        return self._client.get("/api/tags/programs", params=params)

    def add_tags(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._client.post("/api/tags", json_body=payload)

    def remove_tag(
        self,
        *,
        station_id: str,
        schedule_date: str,
        slot_time: str,
        tag: str,
    ) -> dict[str, Any]:
        return self._client.delete(
            "/api/tags",
            params={
                "station_id": station_id,
                "schedule_date": schedule_date,
                "slot_time": slot_time,
                "tag": tag,
            },
        )

    def rename_tag(self, *, old_tag: str, new_tag: str) -> dict[str, Any]:
        return self._client.post("/api/tags/rename", json_body={"old_tag": old_tag, "new_tag": new_tag})

    def list_rules(self) -> dict[str, Any]:
        return self._client.get("/api/tag-rules")

    def create_rule(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._client.post("/api/tag-rules", json_body=payload)

    def preview_rule(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._client.post("/api/tag-rules/preview", json_body=payload)

    def update_rule(self, rule_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        return self._client.put(f"/api/tag-rules/{rule_id}", json_body=payload)

    def delete_rule(self, rule_id: int) -> dict[str, Any]:
        return self._client.delete(f"/api/tag-rules/{rule_id}")

    def list_suggestions(self) -> dict[str, Any]:
        return self._client.get("/api/tag-rules/suggestions")

    def list_exclusions(self) -> dict[str, Any]:
        return self._client.get("/api/tag-exclusions")

    def delete_exclusion(self, exclusion_id: int) -> dict[str, Any]:
        return self._client.delete(f"/api/tag-exclusions/{exclusion_id}")

    def cleanup_exclusions(self) -> dict[str, Any]:
        return self._client.post("/api/tag-exclusions/cleanup", json_body={})
