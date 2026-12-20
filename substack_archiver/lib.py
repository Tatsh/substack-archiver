"""Archiving logic."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from hashlib import sha256
from html import escape
from html.parser import HTMLParser
from operator import itemgetter
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import quote, unquote, urljoin, urlparse
import json
import logging
import re
import time

from typing_extensions import override
from yt_dlp.utils import DownloadError

from .typing import COMMENTS, FAILURES, FILES, IMAGES, MEDIA, POSTS, PUBLICATION

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Sequence

    import requests
    import yt_dlp

    from .typing import (
        ArchivePage,
        Comment,
        CommentsResponse,
        Post,
        Publication,
        Stats,
        SubscriptionsResponse,
    )

__all__ = ('PAID_MEMBERSHIP_STATES', 'PostAssets', 'archive_publication', 'base_url',
           'collect_post_assets', 'iter_posts', 'iter_subscriptions', 'original_image_url',
           'render_post_html')

log = logging.getLogger(__name__)

PAID_MEMBERSHIP_STATES = frozenset({'founding', 'paid'})
"""Membership states that grant access to paid posts.

:meta hide-value:
"""
_ARCHIVE_PAGE_SIZE = 25
_COMPLETE_MARKER = '.complete'
_IMAGE_HOSTS = frozenset({'substack-post-media.s3.amazonaws.com', 'substackcdn.com'})
_IMAGE_FETCH_RE = re.compile(r'^https://substackcdn\.com/image/fetch/[^/]+/(https?(?::|%3A).+)$')
_PAID_AUDIENCES = frozenset({'founding', 'only_paid'})
_SRCSET_SEPARATOR_RE = re.compile(r',\s+')
_SUBSCRIPTIONS_URL = 'https://substack.com/api/v1/subscriptions'
_UNSAFE_FILENAME_RE = re.compile(r'[^\w.-]+')
_VIDEO_SUFFIXES = frozenset({'.mkv', '.mov', '.mp4', '.webm'})


def base_url(publication: Publication) -> str:
    """
    Get the URL used for API requests to a publication.

    The ``substack.com`` subdomain is used even when the publication has a custom domain. That is,
    the session cookie for ``substack.com`` applies to every request.

    Parameters
    ----------
    publication : Publication
        The publication.

    Returns
    -------
    str
        URL without a trailing slash.
    """
    return f'https://{publication["subdomain"]}.substack.com'


def original_image_url(url: str) -> str:
    """
    Get the URL of the original upload behind a resized Substack CDN image URL.

    Parameters
    ----------
    url : str
        Image URL.

    Returns
    -------
    str
        The original URL, or ``url`` if it is not a CDN fetch URL.
    """
    if m := _IMAGE_FETCH_RE.match(url):
        return unquote(m.group(1))
    return url


class PostAssets:
    """URLs referenced by a post body that are saved locally."""
    def __init__(self) -> None:
        self.files: dict[str, str] = {}
        """Map of file attachment URL to local file name."""
        self.images: dict[str, str] = {}
        """Map of image URL as written in the body to the original image URL."""
        self.media: list[tuple[str, str | None]] = []
        """yt-dlp URLs paired with a fixed file name stem, or ``None`` for the default template."""


class _AssetCollector(HTMLParser):
    def __init__(self, base: str) -> None:
        super().__init__(convert_charrefs=True)
        self.assets = PostAssets()
        self._base = base

    def _add_media(self, url: str, stem: str | None) -> None:
        if (url, stem) not in self.assets.media:
            self.assets.media.append((url, stem))

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {k: v for k, v in attrs if v is not None}
        classes = set(attributes.get('class', '').split())
        match tag:
            case 'img' if src := attributes.get('src'):
                self.assets.images[src] = original_image_url(src)
            case 'source' if srcset := attributes.get('srcset'):
                for candidate in _SRCSET_SEPARATOR_RE.split(srcset):
                    if url := candidate.strip().split(' ')[0]:
                        self.assets.images[url] = original_image_url(url)
            case 'a' if ((href := attributes.get('href')) and 'image-link' in classes
                         and urlparse(href).hostname in _IMAGE_HOSTS):
                self.assets.images[href] = original_image_url(href)
            case 'a' if (
                href := attributes.get('href')) and urlparse(href).path.startswith('/api/v1/file/'):
                self.assets.files[href] = _UNSAFE_FILENAME_RE.sub('_',
                                                                  Path(urlparse(href).path).name)
            case 'div' if data := attributes.get('data-attrs'):
                self._handle_data_attrs(classes, data)
            case 'iframe' if (src := attributes.get('src')) and 'youtube' not in src:
                self._add_media(urljoin(self._base, src), None)

    def _handle_data_attrs(self, classes: set[str], data: str) -> None:
        try:
            parsed = json.loads(data)
        except json.JSONDecodeError:
            log.debug('Invalid `data-attrs` value: %s', data)
            return
        if not isinstance(parsed, dict):
            return
        if 'youtube-wrap' in classes and (video_id := parsed.get('videoId')):
            self._add_media(f'https://www.youtube.com/watch?v={video_id}', None)
        elif 'native-video-embed' in classes and (upload_id := parsed.get('mediaUploadId')):
            self._add_media(f'{self._base}/api/v1/video/upload/{upload_id}/src?type=hls',
                            f'video-{upload_id}')
        elif 'native-audio-embed' in classes and (upload_id := parsed.get('mediaUploadId')):
            self._add_media(f'{self._base}/api/v1/audio/upload/{upload_id}/src',
                            f'audio-{upload_id}')


def collect_post_assets(post: Post, base: str) -> PostAssets:
    """
    Collect the images, file attachments, and media of a post.

    Parameters
    ----------
    post : Post
        Post with ``body_html``.
    base : str
        API base URL of the publication.

    Returns
    -------
    PostAssets
        Assets referenced by the post and its metadata.
    """
    collector = _AssetCollector(base)
    collector.feed(post.get('body_html') or '')
    collector.close()
    assets = collector.assets
    media = list[tuple[str, str | None]]()
    if podcast_url := post.get('podcast_url'):
        media.append((podcast_url, f'podcast-{post["id"]}'))
    if (video := post.get('videoUpload')) and (video_id := video.get('id')):
        media.append((f'{base}/api/v1/video/upload/{video_id}/src?type=hls', f'video-{video_id}'))
    if voiceover_id := post.get('voiceover_upload_id'):
        media.append(
            (f'{base}/api/v1/audio/upload/{voiceover_id}/src', f'voiceover-{voiceover_id}'))
    assets.media = media + [x for x in assets.media if x not in media]
    return assets


def _get_json(session: requests.Session, url: str, sleep_time: float, **kwargs: Any) -> Any:
    time.sleep(sleep_time)
    log.debug('GET %s', url)
    r = session.get(url, timeout=60, **kwargs)
    r.raise_for_status()
    return r.json()


def iter_subscriptions(session: requests.Session,
                       sleep_time: float = 0,
                       *,
                       paid_only: bool = True) -> Iterator[tuple[Publication, bool]]:
    """
    Iterate the publications the signed-in user subscribes to.

    Parameters
    ----------
    session : requests.Session
        Session with the ``substack.com`` cookies.
    sleep_time : float
        Seconds to wait before the request.
    paid_only : bool
        Only yield publications with a paid membership.

    Yields
    ------
    tuple[Publication, bool]
        Each publication and whether the membership is paid.
    """
    data = cast('SubscriptionsResponse', _get_json(session, _SUBSCRIPTIONS_URL, sleep_time))
    paid_ids = {
        s['publication_id']
        for s in data['subscriptions'] if s.get('membership_state') in PAID_MEMBERSHIP_STATES
    }
    for publication in sorted(data['publications'], key=itemgetter('subdomain')):
        paid = publication['id'] in paid_ids
        if paid or not paid_only:
            yield publication, paid


def iter_posts(session: requests.Session, base: str, sleep_time: float = 0) -> Iterator[Post]:
    """
    Iterate every post of a publication, newest first.

    Parameters
    ----------
    session : requests.Session
        Session to use.
    base : str
        API base URL of the publication.
    sleep_time : float
        Seconds to wait before each request.

    Yields
    ------
    Post
        Each post without its body.
    """
    cursor: str | None = None
    while True:
        params = {'limit': str(_ARCHIVE_PAGE_SIZE), 'sort': 'new'}
        if cursor:
            params['cursor'] = cursor
        page = cast('ArchivePage',
                    _get_json(session, f'{base}/api/v1/archive', sleep_time, params=params))
        yield from page['posts']
        if not page['posts'] or not (cursor := page.get('nextCursor')):
            return


def _render_comments(comments: Iterable[Comment]) -> str:
    items = ''.join(
        f'<li id="comment-{c["id"]}"><p class="meta"><strong>{escape(c.get("name") or "")}'
        f'</strong> <time datetime="{escape(c["date"])}">{escape(c["date"][:10])}</time></p>' +
        ''.join(f'<p>{escape(line)}</p>'
                for line in (c.get('body') or '[deleted]').splitlines() if line.strip()) +
        _render_comments(c.get('children', [])) + '</li>' for c in comments)
    return f'<ul>{items}</ul>' if items else ''


def _count_comments(comments: Iterable[Comment]) -> int:
    return sum(1 + _count_comments(c.get('children', [])) for c in comments)


def render_post_html(post: Post,
                     body_html: str,
                     comments: Sequence[Comment],
                     media_files: Iterable[str] = ()) -> str:
    """
    Render a standalone HTML page for a post.

    Parameters
    ----------
    post : Post
        The post.
    body_html : str
        Post body with URLs replaced by local paths.
    comments : Sequence[Comment]
        Top-level comments with their replies.
    media_files : Iterable[str]
        Paths of downloaded media files relative to the page.

    Returns
    -------
    str
        The HTML document.
    """
    authors = ', '.join(
        escape(b.get('name', '')) for b in post.get('publishedBylines', []) if b.get('name'))
    media = ''.join(f'<p><{tag} controls src="{escape(quote(f))}"></{tag}></p>' for f in media_files
                    for tag in ('video' if Path(f).suffix in _VIDEO_SUFFIXES else 'audio',))
    subtitle = f'<h2>{escape(s)}</h2>' if (s := post.get('subtitle')) else ''
    comment_section = (f'<section id="comments"><h2>Comments ({_count_comments(comments)})</h2>'
                       f'{_render_comments(comments)}</section>' if comments else '')
    return ('<!DOCTYPE html>\n<html><head><meta charset="utf-8">'
            f'<title>{escape(post["title"])}</title>'
            f'<link rel="canonical" href="{escape(post["canonical_url"])}"></head><body><article>'
            f'<h1>{escape(post["title"])}</h1>{subtitle}<p class="meta">{authors} '
            f'<time datetime="{escape(post["post_date"])}">{escape(post["post_date"][:10])}</time>'
            f' <a href="{escape(post["canonical_url"])}">Original</a></p>{media}{body_html}'
            f'</article>{comment_section}</body></html>\n')


def _download(session: requests.Session, url: str, path: Path) -> bool:
    if path.exists():
        return False
    log.debug('Downloading `%s`.', url)
    with session.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        tmp = path.with_name(f'{path.name}.part')
        with tmp.open('wb') as f:
            for chunk in r.iter_content(chunk_size=65536):
                f.write(chunk)
    tmp.replace(path)
    return True


def _image_file_name(url: str) -> str:
    name = Path(urlparse(url).path).name
    if not name or '.' not in name:
        name = f'{sha256(url.encode()).hexdigest()[:16]}.bin'
    return _UNSAFE_FILENAME_RE.sub('_', name)


def _replace_urls(html: str, replacements: Mapping[str, str]) -> str:
    for url in sorted(replacements, key=len, reverse=True):
        html = html.replace(escape(url), replacements[url]).replace(url, replacements[url])
    return html


def _run_yt_dlp(ydl: yt_dlp.YoutubeDL, url: str, media_dir: Path, stem: str | None,
                default_outtmpl: Mapping[str, str]) -> str | None:
    media_dir = media_dir.resolve()
    ydl.params['paths'] = {'home': str(media_dir)}
    ydl.params['outtmpl'] = ({'default': f'{stem}.%(ext)s'} if stem else dict(default_outtmpl))
    try:
        info = cast('Mapping[str, Any] | None', ydl.extract_info(url, download=True))
    except DownloadError:
        log.warning('yt-dlp failed for `%s`.', url)
        return None
    downloads = cast('Sequence[Mapping[str, Any]]', (info or {}).get('requested_downloads')
                     or ({},))
    if filepath := downloads[0].get('filepath'):
        return Path(filepath).relative_to(media_dir.parent).as_posix()
    return None


def _archive_post(session: requests.Session, ydl: yt_dlp.YoutubeDL, base: str, summary: Post,
                  post_dir: Path, stats: Stats, *, default_outtmpl: Mapping[str, str], paid: bool,
                  sleep_time: float) -> None:
    post = cast('Post', _get_json(session, f'{base}/api/v1/posts/{summary["slug"]}', sleep_time))
    post_dir.mkdir(parents=True, exist_ok=True)
    (post_dir / 'post.json').write_text(json.dumps(post, indent=2, sort_keys=True) + '\n')
    comments: list[Comment] = []
    if post.get('comment_count'):
        comments = cast(
            'CommentsResponse',
            _get_json(session,
                      f'{base}/api/v1/post/{post["id"]}/comments',
                      sleep_time,
                      params={
                          'all_comments': 'true',
                          'sort': 'oldest_first'
                      }))['comments']
        (post_dir /
         'comments.json').write_text(json.dumps(comments, indent=2, sort_keys=True) + '\n')
        stats.increment(COMMENTS, _count_comments(comments))
    assets = collect_post_assets(post, base)
    replacements: dict[str, str] = {}
    for kind, directory, mapping in ((IMAGES, 'images', {
            k: (v, _image_file_name(v))
            for k, v in assets.images.items()
    }), (FILES, 'files', {
            k: (urljoin(base, k), v)
            for k, v in assets.files.items()
    })):
        (post_dir / directory).mkdir(exist_ok=True)
        for written_url, (url, name) in mapping.items():
            replacements[written_url] = f'{directory}/{name}'
            try:
                if _download(session, url, post_dir / directory / name):
                    stats.increment(kind)
            except Exception:
                log.exception('Failed to download `%s`.', url)
                stats.increment(FAILURES)
    media_files: list[str] = []
    for url, stem in assets.media:
        if (path := _run_yt_dlp(ydl, url, post_dir / 'media', stem, default_outtmpl)) is None:
            stats.increment(FAILURES)
            continue
        media_files.append(path)
        stats.increment(MEDIA)
    (post_dir / 'index.html').write_text(
        render_post_html(post, _replace_urls(post.get('body_html') or '', replacements), comments,
                         media_files))
    if post['audience'] in _PAID_AUDIENCES and not paid:
        log.warning('No paid access to `%s`. It will be fetched again on the next run.',
                    post['canonical_url'])
        return
    (post_dir / _COMPLETE_MARKER).touch()
    stats.increment(POSTS)


def _render_index(publication: Publication, posts: Iterable[tuple[Post, str]]) -> str:
    items = ''.join(f'<li><time>{escape(p["post_date"][:10])}</time> '
                    f'<a href="{escape(d)}/index.html">{escape(p["title"])}</a></li>'
                    for p, d in posts)
    return ('<!DOCTYPE html>\n<html><head><meta charset="utf-8">'
            f'<title>{escape(publication["name"])}</title></head><body>'
            f'<h1>{escape(publication["name"])}</h1><ul>{items}</ul></body></html>\n')


def archive_publication(session: requests.Session,
                        ydl: yt_dlp.YoutubeDL,
                        publication: Publication,
                        output_dir: Path,
                        stats: Stats,
                        *,
                        on_update: Callable[[], None] | None = None,
                        paid: bool,
                        refresh: bool = False,
                        sleep_time: float = 1) -> None:
    """
    Archive every post of a publication.

    Posts already archived are skipped unless ``refresh`` is set. A paid post archived without paid
    access is fetched again on the next run.

    Parameters
    ----------
    session : requests.Session
        Session with the ``substack.com`` cookies.
    ydl : yt_dlp.YoutubeDL
        yt-dlp instance for media. The ``paths`` and ``outtmpl`` options are changed for each
        download.
    publication : Publication
        The publication.
    output_dir : Path
        Directory to create the publication directory in.
    stats : Stats
        Statistics to update.
    on_update : Callable[[], None] | None
        Called after each post.
    paid : bool
        Whether the user has a paid membership.
    refresh : bool
        Archive posts again even if already archived.
    sleep_time : float
        Seconds to wait before each API request.
    """
    stats[PUBLICATION] = publication['name']
    base = base_url(publication)
    pub_dir = output_dir / publication['subdomain']
    pub_dir.mkdir(parents=True, exist_ok=True)
    (pub_dir /
     'publication.json').write_text(json.dumps(publication, indent=2, sort_keys=True) + '\n')
    match ydl.params.get('outtmpl'):
        case str() as template:
            default_outtmpl = {'default': template}
        case Mapping() as templates:
            default_outtmpl = dict(templates)
        case _:
            default_outtmpl = {'default': '%(title)s [%(id)s].%(ext)s'}
    index: list[tuple[Post, str]] = []
    for summary in iter_posts(session, base, sleep_time):
        date = datetime.fromisoformat(summary['post_date']).astimezone(UTC).date().isoformat()
        directory = f'{date}-{summary["slug"]}'
        index.append((summary, directory))
        post_dir = pub_dir / directory
        if (post_dir / _COMPLETE_MARKER).exists() and not refresh:
            continue
        try:
            _archive_post(session,
                          ydl,
                          base,
                          summary,
                          post_dir,
                          stats,
                          default_outtmpl=default_outtmpl,
                          paid=paid,
                          sleep_time=sleep_time)
        except Exception:
            log.exception('Failed to archive `%s`.', summary['canonical_url'])
            stats.increment(FAILURES)
        if on_update:
            on_update()
    (pub_dir / 'index.html').write_text(_render_index(publication, index))
    ydl.params['outtmpl'] = default_outtmpl
