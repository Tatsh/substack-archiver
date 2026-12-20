"""Typing helpers."""
from __future__ import annotations

from typing import Any, NotRequired, TypedDict

from archiver_stats import Category, Stats as _BaseStats, StatusLine

__all__ = ('COMMENTS', 'FAILURES', 'FILES', 'IMAGES', 'MEDIA', 'POSTS', 'PUBLICATION',
           'ArchivePage', 'AudioItem', 'Comment', 'CommentsResponse', 'Post', 'Profile',
           'Publication', 'Stats', 'Subscription')

COMMENTS = 'comments'
"""Key of the comment counter.

:meta hide-value:
"""
FAILURES = 'failures'
"""Key of the failure counter.

:meta hide-value:
"""
FILES = 'files'
"""Key of the file attachment counter.

:meta hide-value:
"""
IMAGES = 'images'
"""Key of the image counter.

:meta hide-value:
"""
MEDIA = 'media'
"""Key of the yt-dlp download counter.

:meta hide-value:
"""
POSTS = 'posts'
"""Key of the post counter.

:meta hide-value:
"""
PUBLICATION = 'publication'
"""Key of the status line naming the publication being archived.

:meta hide-value:
"""


class Publication(TypedDict):
    """Publication of a subscription."""

    custom_domain: NotRequired[str | None]
    """Custom domain of the publication, if any."""
    id: int
    """Publication ID."""
    name: str
    """Display name."""
    subdomain: str
    """Subdomain on ``substack.com``."""


class Subscription(TypedDict):
    """Subscription of the signed-in user."""

    publication: Publication
    """Publication subscribed to."""


class Profile(TypedDict):
    """Response of ``/api/v1/user/profile/self``."""

    subscriptions: list[Subscription]
    """Subscriptions of the user."""


class AudioItem(TypedDict):
    """Generated audio of a post, such as a text-to-speech reading."""

    audio_url: NotRequired[str | None]
    """URL of the audio file."""
    status: NotRequired[str | None]
    """Generation status. Only ``'completed'`` items have audio."""
    type: NotRequired[str | None]
    """Kind of audio, such as ``'tts'``."""
    voice_id: NotRequired[str | None]
    """Voice used for the audio."""


class Post(TypedDict):
    """Post as returned by the archive and post endpoints."""

    audience: str
    """Who can read the post, such as ``'everyone'`` or ``'only_paid'``."""
    audio_items: NotRequired[list[AudioItem] | None]
    """Generated audio of the post."""
    body_html: NotRequired[str | None]
    """Post body. Only the post endpoint fills this in."""
    canonical_url: str
    """Public URL of the post."""
    comment_count: NotRequired[int | None]
    """Number of comments."""
    hidden: NotRequired[bool | None]
    """Present when the body is truncated because the user has no access to the full post."""
    id: int
    """Post ID."""
    podcast_url: NotRequired[str | None]
    """URL of the podcast episode audio, if any."""
    post_date: str
    """Publication date in ISO 8601 format."""
    publishedBylines: NotRequired[list[dict[str, Any]]]
    """Authors of the post."""
    slug: str
    """URL slug."""
    subtitle: NotRequired[str | None]
    """Subtitle."""
    title: str
    """Title."""
    videoUpload: NotRequired[dict[str, Any] | None]
    """Video upload of a video post."""
    voiceover_upload_id: NotRequired[str | None]
    """ID of the voiceover audio upload, if any."""


class ArchivePage(TypedDict):
    """Response of ``/api/v1/archive``."""

    nextCursor: NotRequired[str | None]
    """Cursor of the next page, or ``None`` on the last page."""
    posts: list[Post]
    """Posts on this page."""


class Comment(TypedDict):
    """Comment on a post."""

    body: str | None
    """Plain text body. ``None`` when deleted."""
    children: NotRequired[list[Comment]]
    """Replies."""
    date: str
    """Date in ISO 8601 format."""
    id: int
    """Comment ID."""
    name: str | None
    """Display name of the author."""


class CommentsResponse(TypedDict):
    """Response of ``/api/v1/post/{id}/comments``."""

    comments: list[Comment]
    """Top-level comments."""


class Stats(_BaseStats):
    """Live statistics shown in the progress display."""
    def __init__(self) -> None:
        super().__init__((Category(POSTS, 'Posts archived:'), Category(COMMENTS, 'Comments saved:'),
                          Category(IMAGES, 'Images saved:'), Category(FILES, 'Files saved:'),
                          Category(MEDIA, 'Media downloaded:'), Category(FAILURES, 'Failures:')),
                         status_lines=(StatusLine(PUBLICATION, 'Publication:'),))
