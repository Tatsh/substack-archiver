from __future__ import annotations

from typing import TYPE_CHECKING

import requests

from substack_archiver.main import main

if TYPE_CHECKING:
    from pathlib import Path

    from click.testing import CliRunner
    from pytest_mock import MockerFixture

PUBLICATIONS = (({
    'custom_domain': 'www.custom.com',
    'id': 1,
    'name': 'A',
    'subdomain': 'a'
}, True), ({
    'id': 2,
    'name': 'B',
    'subdomain': 'b'
}, False))


def test_main_archives_paid_subscriptions(runner: CliRunner, mocker: MockerFixture,
                                          tmp_path: Path) -> None:
    session = requests.Session()
    session.cookies.set('substack.sid', 'x', domain='substack.com')
    setup_session = mocker.patch('substack_archiver.main.setup_session', return_value=session)
    iter_subscriptions = mocker.patch('substack_archiver.main.iter_subscriptions',
                                      return_value=PUBLICATIONS[:1])
    ydl = mocker.patch('substack_archiver.main.get_configured_yt_dlp').return_value
    archive = mocker.patch('substack_archiver.main.archive_publication')
    mocker.patch('substack_archiver.main.StatusDisplay')
    result = runner.invoke(main, ('-o', str(tmp_path), '-b', 'firefox'))
    assert result.exit_code == 0
    assert setup_session.call_args.args == ('firefox', 'Default')
    assert iter_subscriptions.call_args.kwargs == {'paid_only': True}
    ydl.cookiejar.set_cookie.assert_called_once()
    assert archive.call_args.args[2]['subdomain'] == 'a'
    assert archive.call_args.kwargs['paid'] is True
    assert 'Posts archived: 0' in result.output


def test_main_selects_publications(runner: CliRunner, mocker: MockerFixture) -> None:
    mocker.patch('substack_archiver.main.setup_session', return_value=requests.Session())
    iter_subscriptions = mocker.patch('substack_archiver.main.iter_subscriptions',
                                      return_value=PUBLICATIONS)
    mocker.patch('substack_archiver.main.get_configured_yt_dlp')
    archive = mocker.patch('substack_archiver.main.archive_publication')
    result = runner.invoke(main, ('-q', 'https://custom.com/p/x', 'b.substack.com'))
    assert result.exit_code == 0
    assert iter_subscriptions.call_args.kwargs == {'paid_only': False}
    assert [c.args[2]['subdomain'] for c in archive.call_args_list] == ['a', 'b']


def test_main_unknown_publication(runner: CliRunner, mocker: MockerFixture) -> None:
    mocker.patch('substack_archiver.main.setup_session', return_value=requests.Session())
    mocker.patch('substack_archiver.main.iter_subscriptions', return_value=PUBLICATIONS)
    result = runner.invoke(main, ('nope',))
    assert result.exit_code == 1
    assert 'Not subscribed to: nope' in result.output


def test_main_subscriptions_error(runner: CliRunner, mocker: MockerFixture) -> None:
    mocker.patch('substack_archiver.main.setup_session', return_value=requests.Session())
    mocker.patch('substack_archiver.main.iter_subscriptions', side_effect=requests.HTTPError)
    result = runner.invoke(main, ())
    assert result.exit_code == 1
    assert 'Could not list subscriptions' in result.output


def test_main_cookies_file(runner: CliRunner, mocker: MockerFixture, tmp_path: Path) -> None:
    cookies = tmp_path / 'cookies.txt'
    cookies.write_text('# Netscape HTTP Cookie File\n'
                       '.substack.com\tTRUE\t/\tTRUE\t0\tsubstack.sid\tsecret\n')
    iter_subscriptions = mocker.patch('substack_archiver.main.iter_subscriptions', return_value=())
    mocker.patch('substack_archiver.main.get_configured_yt_dlp')
    result = runner.invoke(main, ('-d', '-c', str(cookies)))
    assert result.exit_code == 0
    assert iter_subscriptions.call_args.args[0].cookies.get('substack.sid') == 'secret'
