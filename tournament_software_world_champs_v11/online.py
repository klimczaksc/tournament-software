"""Server-enforced access control and online account lifecycle."""
import os
import secrets
import hmac
import re
import unicodedata
from flask import request, session, g, abort, redirect, url_for, render_template, flash
from flask_wtf.csrf import CSRFProtect
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix
from sqlalchemy.exc import IntegrityError
from access import configure_access
from palettes import PALETTES, FIELDS, palette_config, parse_palette


def configure_online(app, db, Tournament, Match, Phase, settings_for, save_settings, tournament_view):
    class User(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        username = db.Column(db.String(80), unique=True, nullable=False)
        password_hash = db.Column(db.String(256), nullable=False)
        role = db.Column(db.String(12), nullable=False, default='viewer')
        active = db.Column(db.Boolean, nullable=False, default=True)
        version = db.Column(db.Integer, nullable=False, default=1)

    access=configure_access(app,db,Tournament,Match,Phase,User)

    app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)
    limiter = Limiter(get_remote_address, app=app, storage_uri='memory://', default_limits=[])
    app.view_functions['referee_access'] = limiter.limit('8/minute;60/hour', methods=['POST'])(app.view_functions['referee_access'])
    app.view_functions['referee_action'] = limiter.limit('300/minute', methods=['POST'])(app.view_functions['referee_action'])
    # Authorization runs before CSRF so unauthenticated and viewer writes cannot reach handlers.
    @app.before_request
    def authorize():
        g.user = db.session.get(User, session.get('uid')) if session.get('uid') else None
        if g.user and (not g.user.active or session.get('version') != g.user.version):
            session.clear()
            g.user = None
        public = {'ui_catalog_script', 'language_csrf', 'set_language', 'register', 'login', 'setup', 'health', 'public_tournament', 'public_short', 'public_tournament_logo', 'static', 'referee_page', 'referee_access', 'referee_state', 'referee_action', 'public_live_scores', 'public_event_updates', 'match_statistics', 'match_statistics_data'}
        if request.endpoint in public:
            return
        if not g.user:
            if request.method not in ('GET', 'HEAD', 'OPTIONS'):
                abort(401)
            return redirect(url_for('login'))
        scoped=access['scope']()
        if g.user.role=='organizer':
            if scoped and not access['manage'](g.user,scoped):abort(404)
            if not scoped and request.endpoint not in {'index','create','import_db','help_page','logout','password'}:abort(403)
            return
        if scoped and not access['read'](g.user,scoped):abort(404)
        if request.endpoint in {'accounts', 'export_db'} and g.user.role != 'admin':abort(403)
        if request.method not in ('GET', 'HEAD', 'OPTIONS') and request.endpoint not in {'logout', 'password'} and g.user.role != 'admin':abort(403)

    CSRFProtect(app)

    @app.context_processor
    def identity():
        user = getattr(g, 'user', None)
        return dict(palette_catalog=PALETTES,palette_fields=FIELDS,palette_config=palette_config,current_user=user, is_admin=bool(user and (user.role=='admin' or (user.role=='organizer' and (not getattr(g,'language_tournament',None) or access['manage'](user,g.language_tournament))))), is_superadmin=bool(user and user.role=='admin'), public_view=getattr(g, 'public_view', False))

    @app.after_request
    def headers(response):
        # Only successfully rendered, published spectator pages may be framed.
        # Keep login, admin, referee, API and error responses protected as before.
        public_frame = (
            request.endpoint in {'public_tournament', 'public_short'}
            and getattr(g, 'public_view', False)
            and request.method in {'GET', 'HEAD'}
            and response.status_code == 200
        )
        frame_ancestors = (
            "'self' https://footbag.org.pl https://www.footbag.org.pl"
            if public_frame else "'none'"
        )
        response.headers['X-Content-Type-Options'] = 'nosniff'
        if public_frame:
            response.headers.pop('X-Frame-Options', None)
        else:
            response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Content-Security-Policy'] = f"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; frame-ancestors {frame_ancestors}; base-uri 'self'; form-action 'self'"
        return response

    @app.route('/health')
    def health():
        db.session.execute(db.text('SELECT 1'))
        return {'status': 'ok'}

    @app.route('/setup', methods=['GET', 'POST'])
    @limiter.limit('10/minute')
    def setup():
        if User.query.filter_by(role='admin').first():
            abort(404)
        expected = os.environ.get('SETUP_TOKEN', '')
        token = request.values.get('token', '')
        if not expected or not hmac.compare_digest(expected, token):
            abort(404)
        if request.method == 'POST':
            username = request.form.get('username', '').strip().lower()
            password = request.form.get('password', '')
            if not 3 <= len(username) <= 80 or len(password) < 8:
                flash('Login: 3–80 znaków. Hasło: minimum 8 znaków.')
            else:
                db.session.add(User(username=username, password_hash=generate_password_hash(password), role='admin'))
                db.session.commit()
                flash('Konto administratora utworzone. Zaloguj się.')
                return redirect(url_for('login'))
        return render_template('auth.html', mode='setup', token=token)

    @app.route('/register',methods=['GET','POST'])
    @limiter.limit('20/minute',methods=['POST'])
    @limiter.limit('5/hour',methods=['POST'],deduct_when=lambda response:response.status_code==302 and response.headers.get('Location')==url_for('index'))
    def register():
        if g.user:return redirect(url_for('index'))
        name=''
        errors={}
        if request.method=='POST':
            name=request.form.get('username','').strip().lower()
            password=request.form.get('password','')
            # Use the same login formats as sign-in and admin-created accounts,
            # including email addresses and names containing spaces.
            if not 3<=len(name)<=80 or any(unicodedata.category(char).startswith('C') for char in name):
                errors['username']='Login musi mieć od 3 do 80 znaków. Możesz użyć adresu e-mail.'
            if not 8<=len(password)<=256:
                errors['password']='Hasło musi mieć od 8 do 256 znaków.'
            if password!=request.form.get('password_confirm'):
                errors['password_confirm']='Hasła nie są identyczne. Wpisz ponownie to samo hasło w obu polach.'
            if 'username' not in errors and User.query.filter_by(username=name).first():
                errors['username']='Ten login jest już zajęty.'
            if not errors:
                user=User(username=name,password_hash=generate_password_hash(password),role='organizer')
                try:
                    db.session.add(user);db.session.commit()
                except IntegrityError:
                    db.session.rollback();errors['username']='Ten login jest już zajęty.'
                else:
                    session.clear();session.update(uid=user.id,version=user.version);session.permanent=True
                    return redirect(url_for('index'))
        return render_template('register.html',username=name,errors=errors,first_error=next(iter(errors),None))

    @app.route('/login', methods=['GET', 'POST'])
    @limiter.limit('10/minute;60/hour', methods=['POST'])
    def login():
        if request.method == 'POST':
            user = User.query.filter_by(username=request.form.get('username', '').strip().lower()).first()
            # A real hash for unknown users avoids a fast username-discovery path.
            valid = check_password_hash(user.password_hash if user else dummy_hash, request.form.get('password', ''))
            if user and user.active and valid:
                session.clear()
                session.update(uid=user.id, version=user.version)
                session.permanent = True
                return redirect(url_for('index'))
            flash('Nieprawidłowy login lub hasło.')
        return render_template('auth.html', mode='login')

    @app.route('/logout', methods=['POST'])
    def logout():
        session.clear()
        return redirect(url_for('login'))

    @app.route('/password', methods=['GET', 'POST'])
    @limiter.limit('10/minute', methods=['POST'])
    def password():
        if request.method == 'POST':
            new = request.form.get('password', '')
            if not check_password_hash(g.user.password_hash, request.form.get('current_password', '')) or len(new) < 8:
                flash('Sprawdź obecne hasło. Nowe hasło wymaga minimum 8 znaków.')
            else:
                g.user.password_hash = generate_password_hash(new)
                g.user.version += 1
                db.session.commit()
                session['version'] = g.user.version
                flash('Hasło zmienione.')
                return redirect(url_for('index'))
        return render_template('auth.html', mode='password')

    @app.route('/accounts', methods=['GET', 'POST'])
    def accounts():
        if request.method == 'POST':
            action = request.form.get('action', 'create')
            if action == 'create':
                name = request.form.get('username', '').strip().lower()
                pwd = request.form.get('password', '')
                if not 3 <= len(name) <= 80 or len(pwd) < 8 or User.query.filter_by(username=name).first():
                    flash('Login musi być unikalny (3–80 znaków), hasło: minimum 8 znaków.')
                else:
                    db.session.add(User(username=name, password_hash=generate_password_hash(pwd), role='viewer'))
                    db.session.commit()
                    flash('Utworzono konto tylko do odczytu.')
            else:
                user = db.get_or_404(User, request.form.get('user_id', type=int))
                if user.role == 'admin':
                    abort(400)
                if action == 'toggle':
                    user.active = not user.active
                elif action == 'reset' and len(request.form.get('password', '')) >= 8:
                    user.password_hash = generate_password_hash(request.form['password'])
                else:
                    abort(400)
                user.version += 1
                db.session.commit()
            return redirect(url_for('accounts'))
        users=User.query.order_by(User.id.desc()).all()
        owned={user.id:[] for user in users}
        legacy=[]
        Owner=app.extensions['tournament_owner']
        for tournament,owner_id in db.session.query(Tournament,Owner.user_id).outerjoin(Owner,Tournament.id==Owner.tournament_id).order_by(Tournament.id.desc()).all():
            if owner_id is None:legacy.append(tournament)
            elif owner_id in owned:owned[owner_id].append(tournament)
        return render_template('accounts.html',users=users,owned_tournaments=owned,legacy_tournaments=legacy)

    @app.route('/tournament/<int:tournament_id>/appearance', methods=['POST'])
    def appearance(tournament_id):
        t = db.get_or_404(Tournament, tournament_id)
        style = request.form.get('interface_style')
        if style not in ('classic', 'modern'):
            abort(400)
        data = settings_for(t)
        data['interface_style'] = style
        if 'palette_id' in request.form:
            try:data.update(parse_palette(request.form,data))
            except (ValueError,TypeError):abort(400,'Podaj prawidłową paletę i kolory w formacie #RRGGBB.')
        save_settings(t, data)
        db.session.commit()
        session['interface_style'] = style
        session['appearance_palette'] = palette_config(data)
        flash('Styl interfejsu zapisany.')
        return redirect(url_for('tournament_view', tournament_id=t.id))

    def make_public_slug(t):
        stem = unicodedata.normalize('NFKD', t.name.replace('ł', 'l').replace('Ł', 'L'))
        stem = stem.encode('ascii', 'ignore').decode().lower()
        stem = re.sub(r'[^a-z0-9]+', '-', stem).strip('-')[:48] or 'turniej'
        used = {settings_for(other).get('public_slug') for other in Tournament.query.all()}
        while True:
            slug = stem + '-' + secrets.token_hex(3)
            if slug not in used:
                return slug

    @app.route('/tournament/<int:tournament_id>/publish', methods=['POST'])
    def publish(tournament_id):
        t = db.get_or_404(Tournament, tournament_id)
        data = settings_for(t)
        data['public_enabled'] = request.form.get('published') == 'on'
        # Re-enabling creates a new link; old links stay invalid.
        if data['public_enabled'] and not settings_for(t).get('public_enabled'):
            data['public_token'] = secrets.token_urlsafe(24)
            data['public_slug'] = make_public_slug(t)
        save_settings(t, data)
        db.session.commit()
        return redirect(url_for('tournament_view', tournament_id=t.id))

    @app.route('/players/<token>')
    def public_tournament(token):
        t = next((t for t in Tournament.query.all() if settings_for(t).get('public_enabled') and hmac.compare_digest(settings_for(t).get('public_token', ''), token)), None)
        if not t:
            abort(404)
        g.public_view = True
        return tournament_view(t.id)

    @app.route('/players/<token>/logo')
    def public_tournament_logo(token):
        t = next((t for t in Tournament.query.all() if settings_for(t).get('public_enabled') and hmac.compare_digest(settings_for(t).get('public_token', ''), token)), None)
        if not t:
            abort(404)
        return app.view_functions['tournament_logo'](t.id)

    @app.route('/t/<slug>')
    def public_short(slug):
        t = next((t for t in Tournament.query.all()
                  if settings_for(t).get('public_enabled')
                  and settings_for(t).get('public_slug') == slug), None)
        if not t:
            abort(404)
        g.public_view = True
        return tournament_view(t.id)

    dummy_hash = generate_password_hash(secrets.token_urlsafe(32))
    with app.app_context():
        db.create_all()
        # Existing player links keep working; publish a shorter alias alongside them.
        for t in Tournament.query.all():
            data = settings_for(t)
            if data.get('public_enabled') and not data.get('public_slug'):
                data['public_slug'] = make_public_slug(t)
                save_settings(t, data)
        db.session.commit()
    app.extensions['online_user'] = User
