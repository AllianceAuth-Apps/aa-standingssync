"""Pages for the aa-standingssync screenshots."""


def get_pages(session):
    """Return name, path and optional prepare function for each screenshot."""
    return [
        ("characters", "/standingssync/characters", None),
        ("wars", "/standingssync/wars", None),
    ]
