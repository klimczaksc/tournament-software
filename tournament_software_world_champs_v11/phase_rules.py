"""Atomic phase-rule editing and a separate phase for the championship final."""
from flask import request, abort, flash, redirect, url_for

FINAL_SYSTEMS = {'group_knockout', 'single_elimination', 'double_elimination'}


def is_final_match(match, meta_for):
    md = meta_for(match)
    return (md.get('place_start'), md.get('place_end')) == (1, 2)


def final_defaults(tournament):
    return next((p for p in tournament.phases if p.phase_type == 'final'), None) or next(
        (p for p in tournament.phases if p.phase_type == 'main'), None)


def ensure_final_phase(tournament, db, Phase, meta_for):
    if tournament.system not in FINAL_SYSTEMS:
        return None
    phase = next((p for p in tournament.phases if p.phase_type == 'final'), None)
    if phase is None:
        base = final_defaults(tournament)
        phase = Phase(name='Final', phase_type='final',
                      order_index=max((p.order_index for p in tournament.phases), default=0) + 1,
                      best_of=base.best_of if base else 5, points_to=base.points_to if base else 21)
        tournament.phases.append(phase)
        db.session.flush()
    for match in tournament.matches:
        if is_final_match(match, meta_for):
            match.phase = phase
    return phase


def configure_phase_rules(app, db, Tournament, Phase, meta_for):
    def lock_rules(tournament_id):
        # Referee actions claim a SQLite write lock before recording a point.
        # Take that same lock before checking whether these rules are in use.
        db.session.execute(db.update(Tournament).where(Tournament.id == tournament_id)
                           .values(court_count=Tournament.court_count))
        db.session.expire_all()

    def values(best_of, points_to):
        try:
            bo, points = int(best_of), int(points_to)
        except (ValueError, TypeError):
            abort(400, 'Podaj liczbę setów i limit punktów.')
        if bo not in (1, 3, 5, 7, 9) or not 1 <= points <= 99:
            abort(400, 'Wybierz 1–5 setów do wygrania i limit 1–99 punktów.')
        return bo, points

    def protect_live(matches, old, new):
        if old != new and any(not m.winner_id and meta_for(m).get('actual_start') for m in matches):
            abort(409, 'Nie można zmienić zasad trwającego meczu. Najpierw zakończ mecz.')

    @app.route('/tournament/<int:tournament_id>/rules', methods=['POST'])
    def update_tournament_rules(tournament_id):
        lock_rules(tournament_id)
        t = db.get_or_404(Tournament, tournament_id)
        phases = [p for p in t.phases if p.phase_type != 'final']
        expected = {str(p.id) for p in phases}
        submitted = request.form.getlist('phase_id')
        if set(submitted) != expected or len(submitted) != len(expected):
            abort(400, 'Zapis musi zawierać wszystkie fazy tego turnieju.')
        changes = [(p, values(request.form.get(f'phase_{p.id}_best_of'),
                              request.form.get(f'phase_{p.id}_points_to'))) for p in phases]
        final_values = None
        if t.system in FINAL_SYSTEMS:
            final_values = values(request.form.get('final_best_of'), request.form.get('final_points_to'))
            base = final_defaults(t)
            protect_live([m for m in t.matches if is_final_match(m, meta_for)],
                         (base.best_of, base.points_to) if base else (5, 21), final_values)
        # Validate every row before applying any changes; a failed save is atomic.
        for phase, rule in changes:
            matches = [m for m in t.matches if m.phase_id == phase.id
                       and not (final_values and is_final_match(m, meta_for))]
            protect_live(matches, (phase.best_of, phase.points_to), rule)
        final = ensure_final_phase(t, db, Phase, meta_for) if final_values else None
        for phase, (bo, points) in changes:
            phase.best_of, phase.points_to = bo, points
        if final:
            final.best_of, final.points_to = final_values
        db.session.commit()
        flash('Zapisano zasady wszystkich faz.')
        return redirect(url_for('tournament_view', tournament_id=t.id) + '#settings')

    @app.route('/phase/<int:phase_id>/rules', methods=['POST'])
    def update_phase_rules(phase_id):
        # Backwards compatibility for older open forms and saved integrations.
        phase = db.get_or_404(Phase, phase_id)
        lock_rules(phase.tournament_id)
        rule = values(request.form.get('best_of', phase.best_of), request.form.get('points_to', phase.points_to))
        protect_live([m for m in phase.tournament.matches if m.phase_id == phase.id],
                     (phase.best_of, phase.points_to), rule)
        phase.best_of, phase.points_to = rule
        db.session.commit()
        flash('Phase rules updated.')
        return redirect(url_for('tournament_view', tournament_id=phase.tournament_id) + '#settings')
