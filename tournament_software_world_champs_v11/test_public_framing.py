"""Framing exceptions must never extend to authenticated application panels."""
import os
import tempfile

os.environ.setdefault('DATA_DIR', tempfile.mkdtemp())

from app import app, db, create_tournament, generate_structure, settings_for, save_settings_dict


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
