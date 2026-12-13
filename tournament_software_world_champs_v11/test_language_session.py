"""A language change works after CSRF expiry without weakening write protection."""
import os,re,tempfile,time
import pytest
from itsdangerous import TimestampSigner
os.environ.setdefault('DATA_DIR',tempfile.mkdtemp())


@pytest.fixture
def language_cup(monkeypatch):
    import app as a
    a.app.config.update(TESTING=True,RATELIMIT_ENABLED=False)
    clock=[int(time.time())]
    monkeypatch.setattr(TimestampSigner,'get_timestamp',lambda self:clock[0])
    with a.app.app_context():
        t=a.create_tournament('Long session',4,'round_robin',False,2);a.generate_structure(t)
        cfg=a.settings_for(t);cfg.update(public_enabled=True,public_token='language-long-'+str(t.id),public_slug='language-long-'+str(t.id));a.save_settings_dict(t,cfg)
        User=a.app.extensions['online_user'];u=User(username='language-long-'+str(t.id),password_hash='unused',role='admin');a.db.session.add(u);a.db.session.commit();tid,uid=t.id,u.id
        before=[(m.id,m.player1_id,m.player2_id,m.score_json,m.winner_id,m.notes) for m in t.matches]
    client=a.app.test_client()
    with client.session_transaction() as s:s.update(uid=uid,version=1,referee_grants={'example':{'signature':'kept'}})
    yield a,client,tid,clock,before
    with a.app.app_context():
        a.statistics_services['clear'](tid);a.referee_services['clear'](tid)
        a.db.session.delete(a.db.session.get(a.Tournament,tid));a.db.session.delete(a.db.session.get(User,uid));a.db.session.commit()


def token(client):return re.search(r'const csrfToken=("[^"]+")',client.get('/login').text)[1].strip('"')


def test_fresh_language_token_after_expiry_keeps_tournament_and_session_intact(language_cup):
    a,client,tid,clock,before=language_cup
    stale=token(client);clock[0]+=3701
    assert client.post('/language',data={'language':'en','tournament_id':tid,'csrf_token':stale}).status_code==400
    fresh=client.get('/language/csrf')
    assert fresh.status_code==200 and fresh.headers['Cache-Control']=='no-store'
    assert fresh.json['csrf_token']!=stale
    changed=client.post('/language',data={'language':'en','tournament_id':tid,'csrf_token':fresh.json['csrf_token']},headers={'X-Language-Action':'1','X-CSRFToken':stale})
    assert changed.status_code==200 and changed.json=={'ok':True,'language':'en'}
    with a.app.app_context():
        t=a.db.session.get(a.Tournament,tid)
        assert a.settings_for(t)['language']=='en'
        assert before==[(m.id,m.player1_id,m.player2_id,m.score_json,m.winner_id,m.notes) for m in t.matches]
    with client.session_transaction() as s:assert s['referee_grants']=={'example':{'signature':'kept'}}
    assert '<html lang="en"' in a.app.test_client().get('/players/language-long-'+str(tid)).text


def test_refresh_does_not_disable_csrf_or_grant_guest_tournament_access(language_cup):
    a,client,tid,clock,before=language_cup
    fresh=client.get('/language/csrf').json['csrf_token']
    assert client.post('/language',data={'language':'fr','tournament_id':tid}).status_code==400
    guest=a.app.test_client();other=guest.get('/language/csrf').json['csrf_token']
    assert client.post('/language',data={'language':'fr','tournament_id':tid,'csrf_token':other}).status_code==400
    assert guest.post('/language',data={'language':'fr','tournament_id':tid,'csrf_token':other},headers={'X-Language-Action':'1'}).status_code==403
    assert client.post('/language',data={'language':'fr','tournament_id':tid,'csrf_token':fresh},headers={'X-Language-Action':'1'}).status_code==200


def test_home_language_preference_can_be_saved_without_redirect(language_cup):
    a,client,tid,clock,before=language_cup
    response=client.post('/language',data={'language':'de','next':'/','csrf_token':token(client)},headers={'X-Language-Action':'1'})
    assert response.status_code==200 and response.json['language']=='de'
    assert 'ui_language=de' in response.headers['Set-Cookie']
    with a.app.app_context():assert a.settings_for(a.db.session.get(a.Tournament,tid)).get('language','pl')=='pl'
