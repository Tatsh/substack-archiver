from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast
import json

from yt_dlp.utils import DownloadError
import pytest
import requests

from substack_archiver.lib import (
    archive_publication,
    collect_post_assets,
    iter_posts,
    iter_subscriptions,
    original_image_url,
    render_post_html,
)
from substack_archiver.typing import Stats

if TYPE_CHECKING:
    from pathlib import Path

    from pytest_mock import MockerFixture
    from requests_mock import Mocker

    from substack_archiver.typing import Post, Publication

BASE = 'https://pub.substack.com'
CDN = ('https://substackcdn.com/image/fetch/$s_!AbCd!,w_424,c_limit,f_webp/'
       'https%3A%2F%2Fsubstack-post-media.s3.amazonaws.com%2Fpublic%2Fimages%2Fabc_10x10.png')
ORIGINAL = 'https://substack-post-media.s3.amazonaws.com/public/images/abc_10x10.png'
PUBLICATION: Publication = {'id': 1, 'name': 'Pub', 'subdomain': 'pub'}


def _post(**kwargs: Any) -> Post:
    fields: dict[str, Any] = {
        'audience': 'everyone',
        'canonical_url': 'https://www.pub.com/p/hello',
        'id': 7,
        'post_date': '2026-12-18T22:13:43.227Z',
        'slug': 'hello',
        'title': 'Hello'
    }
    return cast('Post', fields | kwargs)


@pytest.mark.parametrize(('url', 'expected'),
                         [(CDN, ORIGINAL), (ORIGINAL, ORIGINAL),
                          ('https://example.com/a.png', 'https://example.com/a.png')])
def test_original_image_url(url: str, expected: str) -> None:
    assert original_image_url(url) == expected


def test_collect_post_assets() -> None:
    body = (
        f'<a class="image-link" href="{CDN}"><picture><source srcset="{CDN} 424w, {CDN} 848w, ">'
        f'<img src="{CDN}"></picture></a>'
        '<a class="image-link" href="https://example.com/"><img src="https://example.com/b.jpg">'
        '</a><a class="file-embed-button" href="https://pub.substack.com/api/v1/file/x y.pdf">'
        'f</a><div class="youtube-wrap" data-attrs="{&quot;videoId&quot;:&quot;yt1&quot;}">'
        '<iframe src="https://www.youtube-nocookie.com/embed/yt1"></iframe></div>'
        '<div class="native-video-embed" data-attrs="{&quot;mediaUploadId&quot;:&quot;v1&quot;}">'
        '</div><div class="native-audio-embed" '
        'data-attrs="{&quot;mediaUploadId&quot;:&quot;a1&quot;}"></div>'
        '<div class="youtube-wrap" data-attrs="{&quot;videoId&quot;:&quot;yt1&quot;}"></div>'
        '<div class="other" data-attrs="not json"></div><div data-attrs="[1]"></div>'
        '<div class="other" data-attrs="{}"></div>'
        '<iframe src="https://player.vimeo.com/video/1"></iframe>')
    assets = collect_post_assets(
        _post(body_html=body,
              podcast_url='https://api.substack.com/p.mp3',
              videoUpload={'id': 'v2'},
              voiceover_upload_id='vo'), BASE)
    assert assets.images == {
        CDN: ORIGINAL,
        'https://example.com/b.jpg': 'https://example.com/b.jpg'
    }
    assert assets.files == {'https://pub.substack.com/api/v1/file/x y.pdf': 'x_y.pdf'}
    assert assets.media == [
        ('https://api.substack.com/p.mp3', 'podcast-7'),
        (f'{BASE}/api/v1/video/upload/v2/src?type=hls', 'video-v2'),
        (f'{BASE}/api/v1/audio/upload/vo/src', 'voiceover-vo'),
        ('https://www.youtube.com/watch?v=yt1', None),
        (f'{BASE}/api/v1/video/upload/v1/src?type=hls', 'video-v1'),
        (f'{BASE}/api/v1/audio/upload/a1/src', 'audio-a1'),
        ('https://player.vimeo.com/video/1', None),
    ]


def test_iter_posts_follows_cursor(requests_mock: Mocker) -> None:
    requests_mock.get(f'{BASE}/api/v1/archive', [{
        'json': {
            'nextCursor': 'c1',
            'posts': [_post(slug='a')]
        }
    }, {
        'json': {
            'nextCursor': None,
            'posts': [_post(slug='b')]
        }
    }])
    assert [p['slug'] for p in iter_posts(requests.Session(), BASE)] == ['a', 'b']
    assert requests_mock.request_history[1].qs['cursor'] == ['c1']


@pytest.mark.parametrize(('paid_only', 'expected'), [(True, [('b', True)]),
                                                     (False, [('a', False), ('b', True)])])
def test_iter_subscriptions(requests_mock: Mocker, *, paid_only: bool,
                            expected: list[tuple[str, bool]]) -> None:
    requests_mock.get('https://substack.com/api/v1/subscriptions',
                      json={
                          'publications': [{
                              'id': 2,
                              'name': 'B',
                              'subdomain': 'b'
                          }, {
                              'id': 1,
                              'name': 'A',
                              'subdomain': 'a'
                          }],
                          'subscriptions': [{
                              'membership_state': 'free_signup',
                              'publication_id': 1
                          }, {
                              'membership_state': 'paid',
                              'publication_id': 2
                          }]
                      })
    assert [(p['subdomain'], paid)
            for p, paid in iter_subscriptions(requests.Session(), paid_only=paid_only)] == expected


def test_render_post_html() -> None:
    html = render_post_html(_post(publishedBylines=[{
        'name': 'A & B'
    }], subtitle='Sub'), '<p>Body</p>', [{
        'body': 'Hi\n\nthere',
        'children': [{
            'body': None,
            'date': '2026-12-19T00:00:00Z',
            'id': 2,
            'name': 'Bob'
        }],
        'date': '2026-12-18T00:00:00Z',
        'id': 1,
        'name': 'Al'
    }], ['media/a b.mp4', 'media/c.mp3'])
    assert 'A &amp; B' in html
    assert '<h2>Sub</h2>' in html
    assert 'Comments (2)' in html
    assert '[deleted]' in html
    assert '<video controls src="media/a%20b.mp4">' in html
    assert '<audio controls src="media/c.mp3">' in html


def test_render_post_html_without_comments() -> None:
    assert 'id="comments"' not in render_post_html(_post(), '', [])


def _setup_publication(requests_mock: Mocker, post: Post) -> None:
    requests_mock.get(f'{BASE}/api/v1/archive', json={'posts': [post]})
    requests_mock.get(f'{BASE}/api/v1/posts/hello', json=post)
    requests_mock.get(
        f'{BASE}/api/v1/post/7/comments',
        json={'comments': [{
            'body': 'c',
            'date': '2026-12-18T00:00:00Z',
            'id': 1,
            'name': 'n'
        }]})
    requests_mock.get(ORIGINAL, content=b'png')
    requests_mock.get('https://pub.substack.com/api/v1/file/doc.pdf', content=b'pdf')
    requests_mock.get('https://example.com/broken.png', status_code=404)


def test_archive_publication(requests_mock: Mocker, mocker: MockerFixture, tmp_path: Path) -> None:
    post = _post(body_html=(f'<img src="{CDN}"><img src="https://example.com/broken.png">'
                            '<a href="/api/v1/file/doc.pdf">doc</a>'),
                 comment_count=1,
                 podcast_url='https://api.substack.com/p.mp3',
                 videoUpload={'id': 'gone'})
    _setup_publication(requests_mock, post)
    media_dir = tmp_path / 'pub' / '2026-12-18-hello' / 'media'
    ydl = mocker.MagicMock(params={'outtmpl': {'default': 'x'}})
    ydl.extract_info.side_effect = [{
        'requested_downloads': [{
            'filepath': str(media_dir / 'podcast-7.mp3')
        }]
    },
                                    DownloadError('gone')]
    stats = Stats()
    archive_publication(requests.Session(),
                        ydl,
                        PUBLICATION,
                        tmp_path,
                        stats,
                        on_update=mocker.MagicMock(),
                        paid=True,
                        sleep_time=0)
    post_dir = media_dir.parent
    html = (post_dir / 'index.html').read_text()
    assert (post_dir / 'images' / 'abc_10x10.png').read_bytes() == b'png'
    assert (post_dir / 'files' / 'doc.pdf').read_bytes() == b'pdf'
    assert 'src="images/abc_10x10.png"' in html
    assert 'href="files/doc.pdf"' in html
    assert 'media/podcast-7.mp3' in html
    assert json.loads((post_dir / 'comments.json').read_text())[0]['body'] == 'c'
    assert (post_dir / '.complete').exists()
    assert (tmp_path / 'pub' / 'index.html').read_text().count('2026-12-18-hello/index.html') == 1
    assert ydl.params['outtmpl'] == {'default': 'x'}
    assert dict(stats) == {
        'comments': 1,
        'failures': 2,
        'files': 1,
        'images': 1,
        'media': 1,
        'posts': 1,
        'publication': 'Pub'
    }
    requests_mock.reset_mock()
    archive_publication(requests.Session(),
                        ydl,
                        PUBLICATION,
                        tmp_path,
                        Stats(),
                        paid=True,
                        sleep_time=0)
    assert [r.path for r in requests_mock.request_history] == ['/api/v1/archive']


def test_archive_publication_without_paid_access(requests_mock: Mocker, mocker: MockerFixture,
                                                 tmp_path: Path) -> None:
    _setup_publication(requests_mock, _post(audience='only_paid', body_html='<p>Preview</p>'))
    stats = Stats()
    archive_publication(requests.Session(),
                        mocker.MagicMock(params={}),
                        PUBLICATION,
                        tmp_path,
                        stats,
                        paid=False,
                        sleep_time=0)
    assert (tmp_path / 'pub' / '2026-12-18-hello' / 'index.html').exists()
    assert not (tmp_path / 'pub' / '2026-12-18-hello' / '.complete').exists()
    assert stats['posts'] == 0


def test_archive_publication_refresh(requests_mock: Mocker, mocker: MockerFixture,
                                     tmp_path: Path) -> None:
    _setup_publication(
        requests_mock,
        _post(body_html='<img src="https://example.com/image">',
              podcast_url='https://api.substack.com/p.mp3'))
    requests_mock.get('https://example.com/image', content=b'img')
    ydl = mocker.MagicMock(params={'outtmpl': '%(id)s.%(ext)s'})
    ydl.extract_info.return_value = None
    stats = Stats()
    for _ in range(2):
        archive_publication(requests.Session(),
                            ydl,
                            PUBLICATION,
                            tmp_path,
                            stats,
                            paid=True,
                            refresh=True,
                            sleep_time=0)
    images = list((tmp_path / 'pub' / '2026-12-18-hello' / 'images').iterdir())
    assert len(images) == 1
    assert images[0].suffix == '.bin'
    assert stats['images'] == 1
    assert stats['posts'] == 2
    assert stats['failures'] == 2
    assert ydl.params['outtmpl'] == {'default': '%(id)s.%(ext)s'}


def test_archive_publication_post_failure(requests_mock: Mocker, mocker: MockerFixture,
                                          tmp_path: Path) -> None:
    requests_mock.get(f'{BASE}/api/v1/archive', json={'posts': [_post()]})
    requests_mock.get(f'{BASE}/api/v1/posts/hello', status_code=500)
    stats = Stats()
    archive_publication(requests.Session(),
                        mocker.MagicMock(params={}),
                        PUBLICATION,
                        tmp_path,
                        stats,
                        paid=True,
                        sleep_time=0)
    assert stats['failures'] == 1
