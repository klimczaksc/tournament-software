"""Framing exceptions must never extend to authenticated application panels."""
import os
import tempfile
from html.parser import HTMLParser
import pytest

os.environ.setdefault('DATA_DIR', tempfile.mkdtemp())

from app import app, db, Tournament, create_tournament, generate_structure, settings_for, save_settings_dict


@pytest.fixture(autouse=True)
def clean_up_test_tournaments():
    with app.app_context():
        existing = {t.id for t in Tournament.query.all()}
    yield
    with app.app_context():
        for tournament in Tournament.query.all():
            if tournament.id not in existing:
                app.extensions['match_statistics']['clear'](tournament.id)
                app.extensions['referee_services']['clear'](tournament.id)
                db.session.delete(tournament)
        db.session.commit()


class MatchLinks(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.links = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'a' and set(attrs.get('class', '').split()) & {'referee-entry', 'player-statistics'}:
            self.links.append(attrs)


def assert_protected(response):
    assert response.headers['X-Frame-Options'] == 'DENY'
    assert "frame-ancestors 'none';" in response.headers['Content-Security-Policy']


def test_public_player_and_tv_pages_allow_only_approved_frame_ancestors():
    app.config.update(TESTING=True, RATELIMIT_ENABLED=False)
    with app.app_context():
        tournament = create_tournament('Public framing test', 4, 'single_elimination', True, 2)
        generate_structure(tournament)
        token = 'frame-token-' + str(tournament.id)
        slug = 'frame-slug-' + str(tournament.id)
        config = settings_for(tournament)
        config.update(public_enabled=True, public_token=token, public_slug=slug)
        save_settings_dict(tournament, config)
        db.session.commit()
        tid = tournament.id
        mid = tournament.matches[0].id

    client = app.test_client()
    baseline = client.get('/login').headers['Content-Security-Policy']
    approved = "frame-ancestors 'self' https://footbag.org.pl https://www.footbag.org.pl;"
    for path in (f'/players/{token}', f'/t/{slug}'):
        for suffix in ('', '?display=1'):
            for method in ('GET', 'HEAD'):
                response = client.open(path + suffix, method=method)
                assert response.status_code == 200
                assert 'X-Frame-Options' not in response.headers
                assert response.headers['Content-Security-Policy'] == baseline.replace(
                    "frame-ancestors 'none';", approved)
                assert response.headers['X-Content-Type-Options'] == 'nosniff'
                assert response.headers['Referrer-Policy'] == 'same-origin'
                assert response.headers['Cache-Control'] == 'no-store'

    # Query strings, Origin headers and public URL prefixes cannot unlock panels.
    for path in ('/', '/login', '/register', '/setup', '/accounts', '/password',
                 '/health', f'/tournament/{tid}?display=1',
                 f'/updates/{token}', f'/referee/{mid}',
                 f'/match/{mid}/statistics',
                 '/players/wrong', '/t/wrong', f'/players/{token}/logo'):
        assert_protected(client.get(path, headers={'Origin': 'https://footbag.org.pl'}))
    assert_protected(client.post(f'/players/{token}'))

    # The same public URL becomes protected as soon as publication is revoked.
    with app.app_context():
        from app import Tournament
        tournament = db.session.get(Tournament, tid)
        config = settings_for(tournament)
        config['public_enabled'] = False
        save_settings_dict(tournament, config)
        db.session.commit()
    for path in (f'/players/{token}', f'/t/{slug}'):
        response = client.get(path)
        assert response.status_code == 404
        assert_protected(response)


def test_referee_and_statistics_links_escape_the_public_iframe_including_live_updates():
    app.config.update(TESTING=True, RATELIMIT_ENABLED=False)
    with app.app_context():
        tournament = create_tournament('Embedded navigation test', 4, 'single_elimination', True, 2)
        generate_structure(tournament)
        token = 'frame-navigation-' + str(tournament.id)
        slug = token
        config = settings_for(tournament)
        config.update(public_enabled=True, public_token=token, public_slug=slug, referee_enabled=True)
        save_settings_dict(tournament, config)
        app.extensions['referee_services']['ensure'](tournament)
        db.session.commit()

    client = app.test_client()
    pages = [client.get(path + suffix).text
             for path in (f'/players/{token}', f'/t/{slug}')
             for suffix in ('', '?display=1')]
    # Match cards are replaced by live events; their replacement links must also escape.
    patch = client.get(f'/updates/{token}')
    assert patch.status_code == 200
    pages.append(''.join(html for key, html in patch.json['entities'].items() if key.startswith('match:')))
    for html in pages:
        links = MatchLinks(html).links
        assert any('referee-entry' in link['class'] for link in links)
        assert any('player-statistics' in link['class'] for link in links)
        for link in links:
            assert link['target'] == '_blank'
            assert 'noopener' in link['rel'].split()
            response = client.get(link['href'])
            assert response.status_code == 200
            assert_protected(response)
            if 'referee-entry' in link['class']:
                assert 'name="code"' in response.text
                assert 'id="referee-app"' not in response.text
