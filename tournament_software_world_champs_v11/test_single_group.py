"""One group feeds a final and direct classification matches by table position."""
import os,re,tempfile
import pytest
os.environ.setdefault('DATA_DIR',tempfile.mkdtemp())


@pytest.fixture
def cups():
    import app as a
    a.app.config.update(TESTING=True,RATELIMIT_ENABLED=False)
    ids=[]
    def create(n=6,q=2,groups=1,mode='pairs'):
        with a.app.app_context():
            t=a.create_tournament('Single group regression',n,'group_knockout',True,3)
            ids.append(t.id)
            cfg=a.settings_for(t);cfg.update(group_count=groups,qualifiers_per_group=q,single_group_placement=mode)
            a.save_settings_dict(t,cfg);a.db.session.commit();a.generate_structure(t)
            return t.id
    yield a,create
    with a.app.app_context():
        for tid in ids:
            a.statistics_services['clear'](tid);a.referee_services['clear'](tid)
            a.db.session.delete(a.db.session.get(a.Tournament,tid))
        a.db.session.commit()


def finish_groups(a,t):
    groups=[m for m in t.matches if m.bracket.startswith('group_')]
    for m in groups[:-1]:
        winner=m.player1 if m.player1.seed<m.player2.seed else m.player2
        m.winner_id=winner.id;m.loser_id=m.player2_id if winner.id==m.player1_id else m.player1_id
        m.score_json='[[21,0],[21,0]]' if winner.id==m.player1_id else '[[0,21],[0,21]]'
    a.db.session.commit()
    m=groups[-1]
    a.save_match_sets(m,[[21,0],[21,0]] if m.player1.seed<m.player2.seed else [[0,21],[0,21]])


@pytest.mark.parametrize('n',[4,5,6,7])
def test_two_qualifiers_go_directly_to_final_and_remaining_places_play_in_pairs(cups,n):
    a,create=cups;tid=create(n)
    with a.app.app_context():
        t=a.db.session.get(a.Tournament,tid)
        group=[m for m in t.matches if m.bracket.startswith('group_')]
        post=[m for m in t.matches if not m.bracket.startswith('group_')]
        assert len(group)==n*(n-1)//2
        assert len(post)==1+(n-2)//2
        assert all(m.winner_id is None and m.player1_id is None and m.player2_id is None for m in post)
        assert sorted((a.meta_for(m)['place_start'],a.meta_for(m)['place_end']) for m in post)==[(p,p+1) for p in range(1,n,2)]
        ids={m.id for m in t.matches}
        finish_groups(a,t)
        assert {m.id for m in t.matches}==ids
        for m in post:
            md=a.meta_for(m)
            assert {m.player1.seed,m.player2.seed}=={md['place_start'],md['place_end']}
            assert m.phase.phase_type==('final' if md['place_start']==1 else 'main')
        assert len({pid for m in post for pid in (m.player1_id,m.player2_id)})==len(post)*2
        if n%2:
            last=next(p for p in t.players if p.seed==n)
            assert a.placement_map(t)[last.id]==n
        for m in post:a.save_match_sets(m,[[21,0],[21,0],[21,0]] if m.player1.seed<m.player2.seed else [[0,21],[0,21],[0,21]])
        assert [p.seed for p in a.final_ranking(t)]==list(range(1,n+1))
        assert a.tournament_is_complete(t)


def test_four_qualifiers_start_in_semifinals_and_lower_places_still_play_direct_finals(cups):
    a,create=cups;tid=create(8,q=4)
    with a.app.app_context():
        t=a.db.session.get(a.Tournament,tid);finish_groups(a,t)
        post=[m for m in t.matches if not m.bracket.startswith('group_')]
        assert len(post)==6
        semis=[m for m in post if a.meta_for(m)['place_start']==1 and a.meta_for(m)['place_end']==4]
        assert {tuple(sorted([m.player1.seed,m.player2.seed])) for m in semis}=={(1,4),(2,3)}
        for start in (5,7):
            m=next(m for m in post if a.meta_for(m)['place_start']==start)
            assert {m.player1.seed,m.player2.seed}=={start,start+1}
        assert sum(a.closing_match_kind(m)=='final' for m in post)==1
        assert sum(a.closing_match_kind(m)=='bronze' for m in post)==1


def test_multi_group_brackets_and_explicit_legacy_mode_are_unchanged(cups):
    a,create=cups;tid=create(8,groups=2)
    with a.app.app_context():
        t=a.db.session.get(a.Tournament,tid)
        def structure():return [(m.bracket,m.round_name,a.meta_for(m).get('key'),a.meta_for(m).get('sources')) for m in t.matches if not m.bracket.startswith('group_')]
        before=structure();cfg=a.settings_for(t);cfg['single_group_placement']='bracket';a.save_settings_dict(t,cfg);a.db.session.commit();a.generate_structure(t)
        assert structure()==before
    legacy=create(6,mode='bracket')
    with a.app.app_context():
        t=a.db.session.get(a.Tournament,legacy)
        remaining=[m for m in t.matches if m.bracket=='placement']
        assert any(a.meta_for(m)['place_end']-a.meta_for(m)['place_start']>1 for m in remaining)


def test_single_group_option_is_saved_through_organiser_settings(cups):
    a,create=cups;tid=create(6,groups=2,mode='bracket')
    with a.app.app_context():
        User=a.app.extensions['online_user'];u=User(username='single-settings-'+str(tid),password_hash='unused',role='admin');a.db.session.add(u);a.db.session.commit();uid=u.id
    try:
        client=a.app.test_client()
        with client.session_transaction() as s:s.update(uid=uid,version=1)
        token=re.search(r'const csrfToken=("[^"]+")',client.get('/login').text)[1].strip('"')
        assert client.post(f'/tournament/{tid}/settings',data={'group_count':1,'qualifiers_per_group':2,'single_group_placement':'pairs','consolation':'on','generate_after':'1','csrf_token':token}).status_code==302
        with a.app.app_context():
            t=a.db.session.get(a.Tournament,tid)
            assert a.settings_for(t)['single_group_placement']=='pairs'
            assert len([m for m in t.matches if m.bracket.startswith('group_')])==15
            assert len([m for m in t.matches if not m.bracket.startswith('group_')])==3
    finally:
        with a.app.app_context():a.db.session.delete(a.db.session.get(User,uid));a.db.session.commit()


def test_invalid_single_group_qualification_does_not_clear_existing_matches(cups):
    a,create=cups;tid=create(6)
    with a.app.app_context():
        t=a.db.session.get(a.Tournament,tid)
        before=[(m.id,m.score_json,m.winner_id,m.notes) for m in t.matches]
        cfg=a.settings_for(t);cfg['qualifiers_per_group']=1;a.save_settings_dict(t,cfg);a.db.session.commit()
        with pytest.raises(ValueError,match='2'):
            a.generate_group_knockout(t)
        assert before==[(m.id,m.score_json,m.winner_id,m.notes) for m in t.matches]
