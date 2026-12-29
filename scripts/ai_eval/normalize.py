"""Shared normalization of raw task answers into the scoring prediction shapes."""

from __future__ import annotations

from typing import cast

from . import contract as c


def _extraction_prediction(task: str, data: object) -> tuple[dict[str, object], bool] | None:
    if not isinstance(data, dict):
        return None
    document = cast("dict[str, object]", data)
    raw_items = document.get("items")
    if not isinstance(raw_items, list):
        return None
    items: list[dict[str, object]] = []
    for entry in cast("list[object]", raw_items):
        if not isinstance(entry, dict):
            return None
        entry_data = cast("dict[str, object]", entry)
        if task == c.EXTRACTION:
            name = entry_data.get("name")
            type_ = entry_data.get("type")
            description = entry_data.get("description")
            relations = entry_data.get("relations", [])
            if (
                not isinstance(name, str)
                or not isinstance(type_, str)
                or (description is not None and not isinstance(description, str))
                or not isinstance(relations, list)
            ):
                return None
            links: list[dict[str, object]] = []
            for link in cast("list[object]", relations):
                if not isinstance(link, dict):
                    return None
                link_data = cast("dict[str, object]", link)
                if not isinstance(link_data.get("target"), str) or not isinstance(
                    link_data.get("type"), str
                ):
                    return None
                links.append({"target": link_data["target"], "type": link_data["type"]})
            items.append(
                {
                    "name": name,
                    "type": type_,
                    "description": description,
                    "relations": links,
                }
            )
            continue
        summary = entry_data.get("summary")
        detail = entry_data.get("detail")
        quotes = entry_data.get("quotes", [])
        if (
            not isinstance(summary, str)
            or (detail is not None and not isinstance(detail, str))
            or not isinstance(quotes, list)
        ):
            return None
        readings: list[dict[str, object]] = []
        for quote in cast("list[object]", quotes):
            if not isinstance(quote, dict):
                return None
            quote_data = cast("dict[str, object]", quote)
            if not isinstance(quote_data.get("quote"), str):
                return None
            readings.append({"quote": quote_data["quote"]})
        items.append({"summary": summary, "detail": detail, "quotes": readings})
    return {"items": items}, not items


def _interview_prediction(data: object) -> tuple[dict[str, object], bool] | None:
    if not isinstance(data, dict):
        return None
    document = cast("dict[str, object]", data)
    reply = document.get("reply")
    slots = document.get("slots")
    if not isinstance(reply, str) or not isinstance(slots, dict):
        return None
    slot_data = cast("dict[str, object]", slots)
    name = slot_data.get("name")
    content = slot_data.get("content")
    aliases = slot_data.get("aliases")
    tags = slot_data.get("tags")
    if name is not None and not isinstance(name, str):
        return None
    if content is not None and not isinstance(content, str):
        return None
    label_sets: list[list[str]] = []
    for labels in (aliases, tags):
        if labels is None:
            label_sets.append([])
        elif isinstance(labels, list) and all(
            isinstance(label, str) for label in cast("list[object]", labels)
        ):
            label_sets.append(list(cast("list[str]", labels)))
        else:
            return None
    relations = document.get("relations")
    if relations is None:
        relation_list: list[dict[str, object]] = []
    elif isinstance(relations, list):
        relation_list = []
        for link in cast("list[object]", relations):
            if not isinstance(link, dict):
                return None
            link_data = cast("dict[str, object]", link)
            if not isinstance(link_data.get("target"), str) or not isinstance(
                link_data.get("type"), str
            ):
                return None
            note = link_data.get("note")
            if note is not None and not isinstance(note, str):
                return None
            relation_list.append(
                {
                    "target": link_data["target"],
                    "type": link_data["type"],
                    "note": note or "",
                }
            )
    else:
        return None
    suggestion = document.get("suggestion")
    if suggestion is not None and not isinstance(suggestion, str):
        return None
    prediction: dict[str, object] = {
        "reply": reply,
        "name": name or "",
        "aliases": label_sets[0],
        "tags": label_sets[1],
        "content": content or "",
        "relations": relation_list,
    }
    filled = any(
        value.strip()
        for value in (
            name or "",
            content or "",
            *label_sets[0],
            *label_sets[1],
        )
    )
    return prediction, not (filled or relation_list)


def prediction(task: str, data: object) -> tuple[dict[str, object], bool] | None:
    """Normalize a parsed JSON answer; the flag marks an all-empty abstention."""
    if task == c.INTERVIEW:
        return _interview_prediction(data)
    return _extraction_prediction(task, data)
