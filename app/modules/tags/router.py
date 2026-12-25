"""Thin FastAPI router for topic tags, auto-tag rules, and single-date exclusions."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Response

from app.modules.auth import require_admin

from .dependencies import IsAdminDep, TagsServiceDep
from .schemas import (
    AddTagExclusionRequest,
    AddTagRequest,
    DeleteTagRequest,
    RenameTagRequest,
    TagRuleRequest,
    UpdateTagRuleRequest,
)

router = APIRouter()


@router.get("/api/tags", tags=["tags"])
def list_tags(
    response: Response,
    tags_service: TagsServiceDep,
    is_admin: IsAdminDep,
) -> dict[str, Any]:
    """Return merged manual + auto topic tag counts and per-program lookup maps."""
    response.headers["Cache-Control"] = "no-store"
    return tags_service.list_tags(is_admin=is_admin)


@router.get("/api/tags/programs", tags=["tags"])
def list_tagged_programs(
    response: Response,
    tags_service: TagsServiceDep,
    is_admin: IsAdminDep,
    tag: str = Query(default=""),
) -> dict[str, Any]:
    """Return all programs matching a topic tag (manual + auto-applied rules)."""
    response.headers["Cache-Control"] = "no-store"
    return tags_service.list_tagged_programs(tag_filter=tag, is_admin=is_admin)


@router.post("/api/tags", status_code=201, tags=["tags"], dependencies=[Depends(require_admin)])
def add_tags(payload: AddTagRequest, tags_service: TagsServiceDep) -> dict[str, Any]:
    """Attach one or more tags (comma-separated string or list) to a program."""
    raw_tags: list[str] | str = payload.tags if payload.tags is not None else payload.tag
    return tags_service.add_tags(
        station_id=payload.station_id,
        station_name=payload.station_name,
        schedule_date=payload.schedule_date,
        slot_time=payload.slot_time,
        raw_tags=raw_tags,
        program_kn=payload.program_kn,
        program_en=payload.program_en,
        archive_files=payload.archive_files,
    )


@router.delete("/api/tags", tags=["tags"], dependencies=[Depends(require_admin)])
def delete_tag(
    tags_service: TagsServiceDep,
    payload: DeleteTagRequest | None = Body(default=None),
    station_id: str | None = Query(default=None),
    schedule_date: str | None = Query(default=None),
    slot_time: str | None = Query(default=None),
    tag: str | None = Query(default=None),
) -> dict[str, Any]:
    """Remove a tag from a program, suppressing any matching auto-tag rule on that date."""
    st_id = payload.station_id if payload is not None else (station_id or "")
    sched_date = payload.schedule_date if payload is not None else (schedule_date or "")
    s_time = payload.slot_time if payload is not None else (slot_time or "")
    tag_val = payload.tag if payload is not None else (tag or "")
    return tags_service.remove_tag(
        station_id=st_id,
        schedule_date=sched_date,
        slot_time=s_time,
        tag=tag_val,
    )


@router.post("/api/tags/rename", tags=["tags"], dependencies=[Depends(require_admin)])
def rename_tag(payload: RenameTagRequest, tags_service: TagsServiceDep) -> dict[str, Any]:
    """Atomically rename or merge a tag across manual tags, auto-tag rules, and exclusions."""
    return tags_service.rename_tag(old_tag=payload.old_tag, new_tag=payload.new_tag)


@router.get("/api/tag-rules", tags=["tags"], dependencies=[Depends(require_admin)])
def list_tag_rules(tags_service: TagsServiceDep) -> dict[str, Any]:
    """List all declarative auto-tag rules annotated with live schedule match counts."""
    return {"rules": tags_service.list_rules_with_counts()}


@router.post("/api/tag-rules", status_code=201, tags=["tags"], dependencies=[Depends(require_admin)])
def create_tag_rule(payload: TagRuleRequest, tags_service: TagsServiceDep) -> dict[str, Any]:
    """Create a new live-evaluated auto-tag rule."""
    return tags_service.create_rule(
        tag=payload.tag,
        keywords=payload.keywords,
        station_id=payload.station_id,
        slot_time=payload.slot_time,
        time_tolerance_min=payload.time_tolerance_min,
        weekday=payload.weekday,
        enabled=payload.enabled,
    )


@router.post("/api/tag-rules/preview", tags=["tags"], dependencies=[Depends(require_admin)])
def preview_tag_rule(payload: TagRuleRequest, tags_service: TagsServiceDep) -> dict[str, Any]:
    """Dry-run a candidate auto-tag rule against loaded schedules."""
    return tags_service.preview_rule(
        tag=payload.tag,
        keywords=payload.keywords,
        station_id=payload.station_id,
        slot_time=payload.slot_time,
        time_tolerance_min=payload.time_tolerance_min,
        weekday=payload.weekday,
    )


@router.get("/api/tag-rules/suggestions", tags=["tags"], dependencies=[Depends(require_admin)])
def suggest_tag_rules(tags_service: TagsServiceDep) -> dict[str, Any]:
    """Suggest auto-tag rules from repeated manual tags."""
    return {"suggestions": tags_service.suggest_rules()}


@router.put("/api/tag-rules/{rule_id}", tags=["tags"], dependencies=[Depends(require_admin)])
def update_tag_rule(
    rule_id: int,
    payload: UpdateTagRuleRequest,
    tags_service: TagsServiceDep,
) -> dict[str, Any]:
    """Update or toggle an existing auto-tag rule."""
    return tags_service.update_rule(
        rule_id,
        tag=payload.tag,
        keywords=payload.keywords,
        station_id=payload.station_id,
        slot_time=payload.slot_time,
        time_tolerance_min=payload.time_tolerance_min,
        weekday=payload.weekday,
        enabled=payload.enabled,
    )


@router.delete("/api/tag-rules/{rule_id}", tags=["tags"], dependencies=[Depends(require_admin)])
def delete_tag_rule(rule_id: int, tags_service: TagsServiceDep) -> dict[str, Any]:
    """Delete an auto-tag rule by ID."""
    return tags_service.delete_rule(rule_id)


@router.get("/api/tag-exclusions", tags=["tags"], dependencies=[Depends(require_admin)])
def list_tag_exclusions(tags_service: TagsServiceDep) -> dict[str, Any]:
    """List all single-date exclusions hiding auto-applied tags."""
    return {"exclusions": tags_service.list_exclusions()}


@router.post("/api/tag-exclusions", tags=["tags"], dependencies=[Depends(require_admin)])
def add_tag_exclusion(
    payload: AddTagExclusionRequest,
    tags_service: TagsServiceDep,
) -> dict[str, Any]:
    """Hide an auto-tag on one specific broadcast."""
    return tags_service.add_exclusion(
        station_id=payload.station_id,
        schedule_date=payload.schedule_date,
        slot_time=payload.slot_time,
        tag=payload.tag,
    )


@router.delete("/api/tag-exclusions/{exclusion_id}", tags=["tags"], dependencies=[Depends(require_admin)])
def delete_tag_exclusion(exclusion_id: int, tags_service: TagsServiceDep) -> dict[str, Any]:
    """Remove a single-date exclusion so matching auto-tag rules apply again."""
    return tags_service.delete_exclusion(exclusion_id)


@router.post("/api/tag-exclusions/cleanup", tags=["tags"], dependencies=[Depends(require_admin)])
def cleanup_stale_tag_exclusions(tags_service: TagsServiceDep) -> dict[str, Any]:
    """Remove exclusions for tags whose auto-tag rule is disabled or deleted."""
    return tags_service.cleanup_stale_exclusions()
