"""Entry point."""
from __future__ import annotations

from http.cookiejar import MozillaCookieJar
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse
import sys

from archiver_stats import StatusDisplay
from bascom import setup_logging
from requests.adapters import HTTPAdapter
from urllib3 import Retry
from yt_dlp_utils import get_configured_yt_dlp, setup_session
from yt_dlp_utils.constants import (
    DEFAULT_RETRY_BACKOFF_FACTOR,
    DEFAULT_RETRY_STATUS_FORCELIST,
    SHARED_HEADERS,
)
import click
import requests

from .lib import archive_publication, iter_subscriptions
from .typing import Stats

if TYPE_CHECKING:
    from collections.abc import Iterable

    from .typing import Publication

__all__ = ('main',)


def _session_from_cookies_file(path: Path) -> requests.Session:
    session = requests.Session()
    session.headers.update(SHARED_HEADERS)
    session.mount(
        'https://',
        HTTPAdapter(max_retries=Retry(backoff_factor=DEFAULT_RETRY_BACKOFF_FACTOR,
                                      status_forcelist=DEFAULT_RETRY_STATUS_FORCELIST)))
    jar = MozillaCookieJar(path)
    jar.load(ignore_discard=True, ignore_expires=True)
    for cookie in jar:
        session.cookies.set_cookie(cookie)
    return session


def _host(value: str) -> str:
    return (urlparse(value if '://' in value else f'https://{value}').hostname
            or value).removeprefix('www.')


def _matches(publication: Publication, hosts: Iterable[str]) -> bool:
    candidates = {
        publication['subdomain'], f'{publication["subdomain"]}.substack.com',
        (publication.get('custom_domain') or '').removeprefix('www.')
    }
    return any(host in candidates for host in hosts)


@click.command(context_settings={'help_option_names': ('-h', '--help')})
@click.option('-o',
              '--output-dir',
              default='.',
              help='Output directory.',
              type=click.Path(file_okay=False, writable=True, resolve_path=True, path_type=Path))
@click.option('-b', '--browser', default='chrome', help='Browser to read cookies from.')
@click.option('-p', '--profile', default='Default', help='Browser profile.')
@click.option('-c',
              '--cookies',
              default=None,
              type=click.Path(exists=True, dir_okay=False, resolve_path=True, path_type=Path),
              help='Netscape cookies file to use instead of the browser.')
@click.option('-i',
              '--include-free',
              is_flag=True,
              help='Also archive publications without a paid membership.')
@click.option('-r', '--refresh', is_flag=True, help='Archive posts again if already archived.')
@click.option('-S',
              '--sleep-time',
              default=1.0,
              type=float,
              help='Number of seconds to wait between API requests.')
@click.option('-d', '--debug', is_flag=True, help='Enable debug output.')
@click.option('-q', '--quiet', is_flag=True, help='Disable the progress display.')
@click.argument('publications', nargs=-1)
def main(output_dir: Path,
         browser: str,
         profile: str,
         publications: tuple[str, ...],
         cookies: Path | None = None,
         sleep_time: float = 1.0,
         *,
         debug: bool = False,
         include_free: bool = False,
         quiet: bool = False,
         refresh: bool = False) -> None:
    """
    Archive Substack publications you subscribe to.

    With no PUBLICATIONS, every publication with a paid membership is archived. A publication may
    be given as a subdomain, a domain, or a URL.
    """  # ruff: ignore[undocumented-raised-exception]
    setup_logging(debug=debug,
                  loggers={
                      'substack_archiver': {} if debug else {
                          'level': 'WARNING'
                      },
                      'urllib3': {
                          'level': 'WARNING'
                      },
                      'yt_dlp_utils': {} if debug else {
                          'level': 'WARNING'
                      }
                  })
    session = (_session_from_cookies_file(cookies) if cookies else setup_session(
        browser, profile, domains=('substack.com',), setup_retry=True))
    hosts = tuple(_host(x) for x in publications)
    try:
        selected = [(publication, paid) for publication, paid in iter_subscriptions(
            session, sleep_time, paid_only=not (include_free or hosts))
                    if not hosts or _matches(publication, hosts)]
    except requests.HTTPError as e:
        click.echo(
            'Could not list subscriptions. Sign in to Substack in the browser or check the '
            'cookies file.',
            err=True)
        raise click.Abort from e
    if unmatched := [h for h in hosts if not any(_matches(p, (h,)) for p, _ in selected)]:
        click.echo(f'Not subscribed to: {", ".join(unmatched)}', err=True)
        raise click.Abort
    ydl = get_configured_yt_dlp(int(sleep_time), debug=debug)
    for cookie in session.cookies:
        ydl.cookiejar.set_cookie(cookie)
    stats = Stats()
    display = None if debug or quiet else StatusDisplay(stats, stream=sys.stderr)
    if display:
        display.start()
    try:
        for publication, paid in selected:
            if display:
                display.set_message(f'Archiving {publication["name"]}...')
            archive_publication(session,
                                ydl,
                                publication,
                                output_dir,
                                stats,
                                on_update=display.refresh if display else None,
                                paid=paid,
                                refresh=refresh,
                                sleep_time=sleep_time)
    finally:
        if display:
            display.stop()
    click.echo(', '.join(f'{c.label.rstrip(":")}: {v}' for c, v in stats.category_items()),
               err=True)
