"""Independent final rules, atomic bulk saves and the referee's actual scoring."""
import os,re,tempfile
import pytest
os.environ.setdefault('DATA_DIR',tempfile.mkdtemp())


@pytest.fixture
def rules_cup(request):
    import app as a
    a.app.config.update(TESTING=True,RATELIMIT_ENABLED=False)
    system=getattr(request,'param','single_elimination')
    with a.app.app_context():
        t=a.create_tournament('Rules regression',8 if system=='group_knockout' else 4,system,True,3)
        a.generate_structure(t)
        cfg=a.settings_for(t);cfg.update(public_enabled=True,public_token='rules-'+str(t.id),public_slug='rules-'+str(t.id),referee_enabled=True)
        a.save_settings_dict(t,cfg);a.referee_services['ensure'](t)
        User=a.app.extensions['online_user'];u=User(username='rules-admin-'+str(t.id),password_hash='unused',role='admin')
        a.db.session.add(u);a.db.session.commit();tid,uid=t.id,u.id
    client=a.app.test_client()
    with client.session_transaction() as s:s.update(uid=uid,version=1)
    yield a,client,tid
    with a.app.app_context():
        a.statistics_services['clear'](tid);a.referee_services['clear'](tid)
        a.db.session.delete(a.db.session.get(a.Tournament,tid));a.db.session.delete(a.db.session.get(User,uid));a.db.session.commit()


def csrf(client,path='/login'):
    return re.search(r'const csrfToken=("[^"]+")',client.get(path).text)[1].strip('"')


def payload(a,tid,client,main=(3,15),final=(5,21)):
    with a.app.app_context():
        t=a.db.session.get(a.Tournament,tid)
        fields={'phase_id':[str(p.id) for p in t.phases if p.phase_type!='final'],
                'final_best_of':str(final[0]),'final_points_to':str(final[1])}
        for p in t.phases:
            if p.phase_type=='final':continue
            bo,pts=main
            fields[f'phase_{p.id}_best_of']=str(bo);fields[f'phase_{p.id}_points_to']=str(pts)
    fields['csrf_token']=csrf(client)
    return fields


@pytest.mark.parametrize('rules_cup',['group_knockout'],indirect=True)
def test_one_save_changes_every_phase_and_final_without_changing_draw_or_results(rules_cup):
    a,client,tid=rules_cup
    with a.app.app_context():
        t=a.db.session.get(a.Tournament,tid)
        before=[(m.id,m.order_index,m.court_number,m.score_json,m.winner_id,m.notes) for m in t.matches]
    data=payload(a,tid,client)
    result=client.post(f'/tournament/{tid}/rules',data=data,headers={'X-Tournament-Action':'1'})
    assert result.status_code==200 and result.json['ok']
    with a.app.app_context():
        t=a.db.session.get(a.Tournament,tid)
        assert before==[(m.id,m.order_index,m.court_number,m.score_json,m.winner_id,m.notes) for m in t.matches]
        final=next(m for m in t.matches if a.closing_match_kind(m)=='final')
        assert final.phase.phase_type=='final' and (final.phase.best_of,final.phase.points_to)==(5,21)
        assert all((p.best_of,p.points_to)==(3,15) for p in t.phases if p.phase_type!='final')
        assert all(m.phase.phase_type!='final' for m in t.matches if a.closing_match_kind(m)!='final')
    html=client.get(f'/tournament/{tid}').text
    form=re.search(r'<form id="phase-rules-form".*?</form>',html,re.S)[0]
    assert form.count('<button')==1
    assert 'name="final_best_of"' in form and 'name="final_points_to"' in form
    assert not re.search(r'action="/phase/\d+/rules"',html)


@pytest.mark.parametrize('failure',['invalid','missing','foreign'])
def test_failed_bulk_save_is_atomic(rules_cup,failure):
    a,client,tid=rules_cup
    data=payload(a,tid,client)
    with a.app.app_context():
        before=[(p.id,p.best_of,p.points_to) for p in a.db.session.get(a.Tournament,tid).phases]
    if failure=='invalid':data['final_points_to']='oops'
    elif failure=='missing':data.pop('phase_'+data['phase_id'][0]+'_points_to')
    else:data['phase_id'].append('999999999')
    assert client.post(f'/tournament/{tid}/rules',data=data).status_code==400
    with a.app.app_context():assert before==[(p.id,p.best_of,p.points_to) for p in a.db.session.get(a.Tournament,tid).phases]


def test_legacy_tournament_gets_final_rules_and_keeps_them_after_regeneration_and_backup(rules_cup):
    a,client,tid=rules_cup
    with a.app.app_context():
        t=a.db.session.get(a.Tournament,tid);main=next(p for p in t.phases if p.phase_type=='main');final=next(p for p in t.phases if p.phase_type=='final')
        for m in t.matches:
            if m.phase_id==final.id:m.phase=main
        t.phases.remove(final);a.db.session.commit()
        ids={m.id for m in t.matches}
    assert 'name="final_best_of"' in client.get(f'/tournament/{tid}').text
    assert client.post(f'/tournament/{tid}/rules',data=payload(a,tid,client,final=(1,7))).status_code==302
    with a.app.app_context():
        t=a.db.session.get(a.Tournament,tid)
        assert ids=={m.id for m in t.matches}
        assert sum(p.phase_type=='final' for p in t.phases)==1
        a.generate_structure(t)
        final=next(m for m in t.matches if a.closing_match_kind(m)=='final')
        assert (final.phase.best_of,final.phase.points_to)==(1,7)
        imported=a.import_database_json(a.export_database_json(t));copy_id=imported.id
        copied=next(m for m in imported.matches if a.closing_match_kind(m)=='final')
        assert (copied.phase.best_of,copied.phase.points_to)==(1,7)
        a.statistics_services['clear'](copy_id);a.referee_services['clear'](copy_id);a.db.session.delete(imported);a.db.session.commit()


def test_final_referee_uses_its_own_points_and_sets_and_live_rules_cannot_be_changed(rules_cup):
    a,client,tid=rules_cup
    assert client.post(f'/tournament/{tid}/rules',data=payload(a,tid,client,main=(3,7),final=(1,3))).status_code==302
    with a.app.app_context():
        t=a.db.session.get(a.Tournament,tid)
        for m in list(t.matches):
            if m.player1_id and m.player2_id and a.closing_match_kind(m) not in ('final','bronze'):
                a.save_match_sets(m,[[7,0],[7,0]])
        final=next(m for m in t.matches if a.closing_match_kind(m)=='final');mid=final.id
        code=a.db.session.get(a.app.extensions['referee_score'],mid).desk_code
    referee=a.app.test_client();path=f'/referee/{mid}';token=csrf(referee,path)
    assert referee.post(path+'/access',data={'code':code,'csrf_token':token}).status_code==302
    state=referee.get(path+'/state').json
    assert (state['best_of'],state['points_to'])==(1,3)
    state=referee.post(path+'/action',json={'action':'start','revision':state['revision']},headers={'X-CSRFToken':token}).json
    changed=payload(a,tid,client,main=(3,7),final=(3,15))
    assert client.post(f'/tournament/{tid}/rules',data=changed).status_code==409
    for _ in range(3):
        result=referee.post(path+'/action',json={'action':'point','side':0,'revision':state['revision']},headers={'X-CSRFToken':token})
        assert result.status_code==200;state=result.json
    assert state['awaiting_confirmation'] and state['sets']==[[3,0]]
    assert referee.post(path+'/action',json={'action':'finish','revision':state['revision']},headers={'X-CSRFToken':token}).status_code==200
    with a.app.app_context():
        final=a.db.session.get(a.Match,mid)
        assert final.winner_id and final.score_json=='[[3, 0]]'
        assert (final.phase.best_of,final.phase.points_to)==(1,3)


def test_bulk_rules_require_login_manage_access_and_csrf(rules_cup):
    a,client,tid=rules_cup
    data=payload(a,tid,client)
    assert a.app.test_client().post(f'/tournament/{tid}/rules',data=data).status_code==401
    assert client.post(f'/tournament/{tid}/rules',data={}).status_code==400
    with a.app.app_context():
        User=a.app.extensions['online_user'];u=User(username='rules-viewer-'+str(tid),password_hash='unused',role='viewer')
        a.db.session.add(u);a.db.session.commit();uid=u.id
    viewer=a.app.test_client()
    with viewer.session_transaction() as s:s.update(uid=uid,version=1)
    assert viewer.post(f'/tournament/{tid}/rules',data=data).status_code==403
    with a.app.app_context():a.db.session.delete(a.db.session.get(User,uid));a.db.session.commit()


def test_legacy_phase_upgrade_keeps_matches_and_custom_phase_rules(rules_cup):
    a,client,tid=rules_cup
    with a.app.app_context():
        t=a.db.session.get(a.Tournament,tid);main=next(p for p in t.phases if p.phase_type=='main');final=next(p for p in t.phases if p.phase_type=='final')
        for m in t.matches:
            if m.phase_id==final.id:m.phase=main
        t.phases.remove(final);main.best_of=3;main.points_to=15;a.db.session.commit()
        ids={m.id for m in t.matches}
        a.ensure_phases_for_system(t)
        assert ids=={m.id for m in t.matches}
        assert all((p.best_of,p.points_to)==(3,15) for p in t.phases)
