"""Helpers for standingssync."""

import json
from pathlib import Path

from django.contrib.auth.models import User


def store_json(data, filename: str) -> None:
    """Store data as JSON in a file."""
    path = Path.cwd() / f"{filename}.json"
    with path.open("w", encoding="utf-8") as file:
        json.dump(data, file, indent=4)


def fetch_organization_ids(user: User) -> set[int]:
    """Return IDs of all alliances and corporations the user has a character in."""
    ids = user.character_ownerships.values_list(
        "character__alliance_id", "character__corporation_id"
    )
    return {
        organization_id for row in ids for organization_id in row if organization_id
    }
