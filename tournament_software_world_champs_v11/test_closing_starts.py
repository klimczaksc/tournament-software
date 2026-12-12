"""Closing games may start while unrelated placement games are unfinished."""
from datetime import datetime
from types import SimpleNamespace
import re
import os
import tempfile
import pytest

os.environ.setdefault('DATA_DIR',tempfile.mkdtemp())
from timetable import build_timetable


def test_live_closing_times_wait_for_feeders_but_not_unrelated_placement_batches():
    now=datetime(2030,5,1,10,40)
    def match(mid,court,p1,p2,**md):
        return SimpleNamespace(id=mid,order_index=mid,court_number=court,player1_id=p1,
            player2_id=p2,winner_id=None,bracket='main',md=md)
    a=match(1,1,1,3,key='sf1',actual_start='2030-05-01T10:00',actual_end='2030-05-01T10:30');a.winner_id=1
    b=match(2,2,2,4,key='sf2',actual_start='2030-05-01T10:00',actual_end='2030-05-01T10:30');b.winner_id=2
    placement=match(3,3,5,6,actual_start='2030-05-01T10:00',schedule_batch=1)
    waiting=match(4,3,7,8,schedule_batch=2)
    bronze=match(5,1,3,4,place_start=3,place_end=4,schedule_batch=3,
        sources=[{'kind':'loser','match_key':key} for key in ('sf1','sf2')])
    final=match(6,2,1,2,place_start=1,place_end=2,schedule_batch=4,
        sources=[{'kind':'winner','match_key':key} for key in ('sf1','sf2')])
    matches=[a,b,placement,waiting,bronze,final]
    closing=lambda m: m.md.get('place_start') in (1,3)
    def build(planned=False):
        return build_timetable(SimpleNamespace(system='single_elimination'),matches,
            {'schedule_start':'2030-05-01T10:00','match_minutes':30},lambda m:m.md,closing,now,planned=planned)
    live=build()
    assert live[bronze.id]['start']==live[final.id]['start']==now
    assert live[waiting.id]['end']>now
    published=build(planned=True)
    assert published[bronze.id]['start']>=published[waiting.id]['end']
    assert published[final.id]['start']>=published[bronze.id]['end']
    # A semifinal still in progress remains a real feeder/player dependency.
    a.winner_id=None;a.md.pop('actual_end')
    assert build()[final.id]['start']>=build()[a.id]['end']
    # A manual time floor remains authoritative.
    final.md['manual_start']='2030-05-01T12:00'
    assert build()[final.id]['start']==datetime(2030,5,1,12)


@pytest.fixture
def closing_cup(monkeypatch):
    import app as a
    a.app.config.update(TESTING=True,RATELIMIT_ENABLED=False)
    monkeypatch.setattr(a,'local_now',lambda cfg:datetime(2030,5,1,10,40))
    with a.app.app_context():
        t=a.create_tournament('Independent closing starts',12,'single_elimination',True,3)
        players=list(t.players)
        phase=a.Phase(tournament_id=t.id,name='Knockout',phase_type='main',points_to=21,best_of=3)
        a.db.session.add(phase);a.db.session.flush()
        rows=[]
        for order,(p1,p2,court) in enumerate([(0,2,1),(1,3,2),(4,5,3),(2,3,1),(0,1,2)],1):
            m=a.Match(tournament_id=t.id,phase_id=phase.id,order_index=order,court_number=court,
                player1_id=players[p1].id,player2_id=players[p2].id,bracket='main')
            md={}
            if order<=2:
                m.winner_id=m.player1_id;m.loser_id=m.player2_id;m.score_json='[[21,0],[21,0]]'
                md.update(key='sf'+str(order),actual_start='2030-05-01T10:00',actual_end='2030-05-01T10:30')
            elif order==3:md['actual_start']='2030-05-01T10:00'
            else:md.update(place_start=3 if order==4 else 1,place_end=4 if order==4 else 2,
                sources=[{'kind':'loser' if order==4 else 'winner','match_key':key} for key in ('sf1','sf2')])
            a.set_meta(m,md);a.db.session.add(m);rows.append(m)
        cfg=a.settings_for(t);cfg.update(schedule_start='2030-05-01T10:00',public_enabled=True,
            public_token='closing-'+str(t.id),public_slug='closing-'+str(t.id),referee_enabled=True)
        a.save_settings_dict(t,cfg);a.db.session.commit();a.referee_services['ensure'](t)
        User=a.app.extensions['online_user'];u=User(username='closing-test-'+str(t.id),password_hash='unused',role='admin')
        a.db.session.add(u);a.db.session.commit();tid,uid,ids=t.id,u.id,[m.id for m in rows]
    yield a,tid,uid,ids
    with a.app.app_context():
        a.statistics_services['clear'](tid);a.referee_services['clear'](tid)
        a.db.session.delete(a.db.session.get(a.Tournament,tid))
        a.db.session.delete(a.db.session.get(User,uid));a.db.session.commit()


def csrf(client,path='/login'):
    return re.search(r'const csrfToken=("[^"]+")',client.get(path).text)[1].strip('"')


def test_admin_starts_bronze_and_final_while_placement_and_bronze_are_unfinished(closing_cup):
    a,tid,uid,ids=closing_cup
    admin=a.app.test_client();token=csrf(admin)
    with admin.session_transaction() as s:s.update(uid=uid,version=1)
    for mid in ids[3:]:
        response=admin.post('/match/'+str(mid)+'/timing',data={'action':'start','csrf_token':token})
        assert response.status_code==302
    with a.app.app_context():
        for mid in ids[2:]:
            m=a.db.session.get(a.Match,mid)
            assert not m.winner_id and a.meta_for(m).get('actual_start')
        assert len(a.db.session.get(a.Tournament,tid).matches)==5


@pytest.mark.parametrize('conflict',['court','player','missing'])
def test_closing_start_still_rejects_busy_courts_players_and_missing_participants(closing_cup,conflict):
    a,tid,uid,ids=closing_cup
    with a.app.app_context():
        m=a.db.session.get(a.Match,ids[4]);active=a.db.session.get(a.Match,ids[2])
        if conflict=='court':m.court_number=active.court_number
        elif conflict=='player':m.player1_id=active.player1_id
        else:m.player1_id=None
        a.db.session.commit()
    admin=a.app.test_client();token=csrf(admin)
    with admin.session_transaction() as s:s.update(uid=uid,version=1)
    assert admin.post('/match/'+str(ids[4])+'/timing',data={'action':'start','csrf_token':token}).status_code==400
    with a.app.app_context():assert not a.meta_for(a.db.session.get(a.Match,ids[4])).get('actual_start')
