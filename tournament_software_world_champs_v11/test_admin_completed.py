"""Completed admin lists and manual results without fictitious referee timing."""
import os,re,tempfile
import pytest
from html.parser import HTMLParser
os.environ.setdefault('DATA_DIR',tempfile.mkdtemp())


class Lists(HTMLParser):
    def __init__(self,text):
        super().__init__();self.stack=[];self.cards={};self.feed(text)
    def handle_starttag(self,tag,attrs):
        d=dict(attrs)
        if tag not in {'input','img','br','hr','meta','link','source','wbr','area','base','col','embed','param','track'}:
            self.stack.append((tag,d.get('data-event-list')))
        if d.get('data-event-key','').startswith('match:'):
            self.cards[d['data-event-key']]=next((name for _,name in reversed(self.stack) if name),None)
    def handle_endtag(self,tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:self.stack=self.stack[:i];break


@pytest.fixture
def cup():
    import app as a
    a.app.config.update(TESTING=True,RATELIMIT_ENABLED=False)
    with a.app.app_context():
        t=a.create_tournament('Admin completed regression',4,'round_robin',False,2);a.generate_structure(t)
        cfg=a.settings_for(t);cfg.update(schedule_start='2026-01-01T10:00',referee_enabled=True,public_enabled=True,public_token='completed-'+str(t.id),public_slug='completed-'+str(t.id));a.save_settings_dict(t,cfg)
        for p in t.phases:p.best_of=1;p.points_to=3
        a.referee_services['ensure'](t)
        User=a.app.extensions['online_user'];u=User(username='completed-admin-'+str(t.id),password_hash='unused',role='admin');a.db.session.add(u);a.db.session.commit()
        tid,uid,mid=t.id,u.id,t.matches[0].id
    c=a.app.test_client()
    with c.session_transaction() as s:s.update(uid=uid,version=1)
    yield a,c,tid,mid
    with a.app.app_context():
        a.statistics_services['clear'](tid);a.referee_services['clear'](tid)
        a.db.session.delete(a.db.session.get(a.Tournament,tid));a.db.session.delete(a.db.session.get(User,uid));a.db.session.commit()


def csrf(client,path='/login'):
    return re.search(r'const csrfToken=("[^"]+")',client.get(path).text)[1].strip('"')


def test_manual_result_needs_no_start_moves_to_completed_and_can_be_corrected_or_cleared(cup):
    a,c,tid,mid=cup;token=csrf(c);url=f'/tournament/{tid}'
    assert Lists(c.get(url).text).cards[f'match:{mid}']=='admin-upcoming'
    initial=c.get(url+'/updates').json
    saved=c.post(f'/match/{mid}/result',data={'set_1_p1':3,'set_1_p2':0,'csrf_token':token},headers={'X-Tournament-Action':'1'})
    assert saved.status_code==200 and saved.json['ok']
    with a.app.app_context():
        m=a.db.session.get(a.Match,mid);md=a.meta_for(m)
        assert m.winner_id and md['result_source']=='admin' and not md.get('actual_start')
        assert a.db.session.get(a.app.extensions['match_duration_sample'],mid) is None
    page=c.get(url).text
    assert Lists(page).cards[f'match:{mid}']=='admin-completed'
    assert 'Wynik ręczny · bez sędziego' in page
    completed=page.split('id="completed-matches"',1)[1]
    assert f'action="/match/{mid}/result"' in completed
    assert not re.match(r'[^>]*\bopen\b',completed)
    patch=c.get(url+'/updates?cursor='+initial['cursor']).json
    assert f'match:{mid}' in patch['layout']['completed']
    assert f'match:{mid}' not in patch['layout']['upcoming']
    assert f'match:{mid}' in patch['entities']
    assert '3-0' in a.app.test_client().get('/players/completed-'+str(tid)).text
    assert c.post(f'/match/{mid}/result',data={'set_1_p1':0,'set_1_p2':3,'csrf_token':token}).status_code==302
    with a.app.app_context():assert a.db.session.get(a.Match,mid).winner_id==a.db.session.get(a.Match,mid).player2_id
    assert c.post(f'/match/{mid}/result',data={'csrf_token':token}).status_code==302
    assert Lists(c.get(url).text).cards[f'match:{mid}']=='admin-upcoming'
    with a.app.app_context():assert 'result_source' not in a.meta_for(a.db.session.get(a.Match,mid))


def test_referee_confirmation_has_separate_origin_and_admin_live_layout(cup):
    a,c,tid,mid=cup
    with a.app.app_context():code=a.db.session.get(a.app.extensions['referee_score'],mid).desk_code
    referee=a.app.test_client();referee.environ_base['REMOTE_ADDR']='198.51.100.194';path=f'/referee/{mid}';token=csrf(referee,path)
    assert referee.post(path+'/access',data={'code':code,'csrf_token':token}).status_code==302
    state=referee.get(path+'/state').json
    for action in ['start','point','point','point','finish']:
        result=referee.post(path+'/action',json={'action':action,'side':0,'revision':state['revision']},headers={'X-CSRFToken':token})
        assert result.status_code==200;state=result.json
    with a.app.app_context():
        md=a.meta_for(a.db.session.get(a.Match,mid))
        assert md['result_source']=='referee' and md.get('actual_start')
    assert Lists(c.get(f'/tournament/{tid}').text).cards[f'match:{mid}']=='admin-completed'
    assert f'match:{mid}' in c.get(f'/tournament/{tid}/updates').json['layout']['completed']


def test_long_open_panel_can_refresh_csrf_then_save_once_and_receive_live_layout(cup,monkeypatch):
    import time
    from itsdangerous import TimestampSigner
    a,c,tid,mid=cup
    clock=[int(time.time())]
    monkeypatch.setattr(TimestampSigner,'get_timestamp',lambda self:clock[0])
    stale=csrf(c);clock[0]+=3701
    headers={'X-Tournament-Action':'1'}
    payload={'set_1_p1':3,'set_1_p2':0,'csrf_token':stale}
    rejected=c.post(f'/match/{mid}/result',data=payload,headers=headers)
    assert rejected.status_code==400 and rejected.is_json
    assert rejected.json['ok'] is False and rejected.json['messages']
    with a.app.app_context():assert a.db.session.get(a.Match,mid).winner_id is None
    fresh=c.get('/language/csrf').json['csrf_token']
    assert fresh!=stale
    saved=c.post(f'/match/{mid}/result',data={**payload,'csrf_token':fresh},headers={**headers,'X-CSRFToken':fresh})
    assert saved.status_code==200 and saved.json['ok']
    assert f'match:{mid}' in c.get(f'/tournament/{tid}/updates').json['layout']['completed']
    with a.app.app_context():
        match=a.db.session.get(a.Match,mid)
        assert a.score_sets(match.score_json)==[[3,0]] and a.meta_for(match)['result_source']=='admin'
    assert c.post(f'/match/{mid}/result',data=payload).mimetype=='text/html'
    guest=a.app.test_client();denied=guest.post(f'/match/{mid}/result',data=payload,headers=headers)
    assert denied.status_code==401 and denied.is_json and not denied.json['ok']
