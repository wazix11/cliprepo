from flask import current_app, render_template, flash, redirect, url_for, request, session
import math, os, json, subprocess
from datetime import datetime, timezone
from flask_login import current_user, login_required
from app.dash import bp
from dotenv import load_dotenv
from decorators import rank_required
from app.models import *
from sqlalchemy import or_, text, func
from app.dash.forms import *
from app.utils.get_twitch_clips import get_clips_by_broadcaster_id
from app.utils.get_twitch_users import get_user_by_login
from app.scheduler.tasks.update_clips import is_available_in_clip_player

load_dotenv(override=True)
EMBED_PARENT = os.environ.get('EMBED_PARENT')

def set_session_filters(route, page=1, size=20, order='asc', sort='id', search=''):
    session[route] = {
        'page': page,
        'size': size,
        'order': order,
        'sort': sort,
        'search': search
    }

def get_session_filters(route):
    if route in session:
        return session[route]
    
def get_value(request_value, session_value, default):
    if request_value is not None:
        return request_value
    if session_value is not None:
        return session_value
    return default

@bp.context_processor
def inject_sidebar_labels():
    sidebar_labels = Status.query.order_by('id')
    return dict(sidebar=sidebar_labels)

def get_git_revision_hash():
    try:
        return subprocess.check_output(['git', 'rev-parse', '--short', 'HEAD'], cwd=current_app.root_path).strip().decode('ascii')
    except (subprocess.CalledProcessError, FileNotFoundError):
        return 'Unknown'

@bp.context_processor
def inject_commit_version():
    commit_version = get_git_revision_hash()
    return dict(commit_version=commit_version)

def format_duration(seconds):
    seconds = int(seconds)
    days = seconds // 86400
    hours = (seconds % 86400) // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    
    if days > 0:
        return f"{days}d {hours}h {minutes}m {secs}s"
    elif hours > 0:
        return f"{hours}h {minutes}m {secs}s"
    elif minutes > 0:
        return f"{minutes}m {secs}s"
    else:
        return f"{secs}s"

def get_permissions():
    return {
        'clips': Clip.permissions_for(current_user),
        'users': User.permissions_for(current_user),
        'categories': Category.permissions_for(current_user),
        'themes': Theme.permissions_for(current_user),
        'subjects': Subject.permissions_for(current_user),
        'subject_categories': SubjectCategory.permissions_for(current_user),
        'statuses': Status.permissions_for(current_user),
        'layouts': Layout.permissions_for(current_user)
    }

# 
# 
# 
# 
# Dashboard
# 
# 
# 
#
@bp.route('/dashboard')
@login_required
@rank_required('SUPERADMIN', 'ADMIN', 'MODERATOR')
def dashboard():
    total_clips = Clip.query.count()
    unsorted_clips = Clip.query.filter(Clip.status_id == 1).count()
    clips_without_subjects = Clip.query.join(Status, Clip.status_id == Status.id).filter(Status.type != 'Hidden', Clip.subjects == None).count()
    clips_without_themes = Clip.query.join(Status, Clip.status_id == Status.id).filter(Status.type != 'Hidden', Clip.themes == None).count()
    clips_without_category = Clip.query.join(Status, Clip.status_id == Status.id).filter(Status.type != 'Hidden', Clip.category_id == None).count()
    clips_without_layout = Clip.query.join(Status, Clip.status_id == Status.id).filter(Status.type != 'Hidden', Clip.layout_id == None).count()
    total_views = db.session.query(func.sum(Clip.view_count)).scalar() or 0
    total_upvotes = db.session.query(upvotes).count()
    unique_clippers = db.session.query(Clip.creator_id).distinct().count()
    average_duration = db.session.query(func.avg(Clip.duration)).scalar() or 0
    total_duration = db.session.query(func.sum(Clip.duration)).scalar() or 0
    total_duration_formatted = format_duration(total_duration)

    stats = {
        'total_clips': total_clips,
        'unsorted_clips': unsorted_clips,
        'clips_without_subjects': clips_without_subjects,
        'clips_without_themes': clips_without_themes,
        'clips_without_category': clips_without_category,
        'clips_without_layout': clips_without_layout,
        'total_views': total_views,
        'total_upvotes': total_upvotes,
        'unique_clippers': unique_clippers,
        'average_duration': average_duration,
        'total_duration': total_duration_formatted
    }

    return render_template(
        'dash/dashboard.html',
        title='Dashboard',
        stats=stats
    )
    
# 
# 
# 
# 
# Clips
# 
# 
# 
#
@bp.route('/dashboard/clips')
@login_required
@rank_required('SUPERADMIN', 'ADMIN', 'MODERATOR')
def dash_clips():
    filters = get_session_filters('clips')
    page = get_value(request.args.get('page', type=int), filters.get('page') if filters else None, 1)
    size = get_value(request.args.get('size', type=int), filters.get('size') if filters else None, 20)
    order = get_value(request.args.get('order', type=str), filters.get('order') if filters else None, 'desc')
    sort = get_value(request.args.get('sort', type=str), filters.get('sort') if filters else None, 'id')
    search = get_value(request.args.get('search', type=str), filters.get('search') if filters else None, '')
    set_session_filters('clips', page, size, order, sort, search)
    columns = {
        'id': 'ID',
        'broadcaster_name': 'Broadcaster',
        'creator_name': 'Creator',
        'title': 'Title',
        'title_override': 'Title Override',
        'view_count': 'Views',
        'created_at': 'Created At',
        'duration': 'Duration',
        'notes': 'Notes',
        'is_available_in_clip_player': 'In Clip Player',
        'category': 'Category',
        'status': 'Status',
        'themes': 'Themes',
        'subjects': 'Subjects',
        'layout': 'Layout',
        'updated_by': 'Updated By',
        'updated_at': 'Updated At',
        'twitch_id': 'Twitch ID',
    }

    or_filters = [
        Clip.twitch_id.ilike(f'%{search}%'),
        Clip.broadcaster_name.ilike(f'%{search}%'),
        Clip.creator_name.ilike(f'%{search}%'),
        Clip.title.ilike(f'%{search}%'),
        Clip.title_override.ilike(f'%{search}%'),
        Clip.notes.ilike(f'%{search}%')
    ]

    # Make sure the sort input is valid
    if sort in columns.keys() and sort not in ['category', 'status', 'themes', 'subjects']:
        query = (
            Clip.query
            .join(Status, Clip.status_id == Status.id)
            .filter(Status.type != 'Hidden')
            .filter(
                or_(*or_filters)
            )
            .order_by(getattr(Clip, sort).desc() if order == 'desc' else getattr(Clip, sort).asc())
        )
    else:
        # Default to sort by id
        query = (
            Clip.query
            .join(Status, Clip.status_id == Status.id)
            .filter(Status.type != 'Hidden')
            .filter(
                or_(*or_filters)
            )
            .order_by(Clip.id.desc() if order == 'desc' else Clip.id.desc())
        )
    # Default to page 1 if page number isn't valid
    if page > math.ceil(query.count()/size) or page < 1:
        page = 1
    clips = db.paginate(query, page=page, per_page=size, error_out=False)
    pages = clips.iter_pages(left_edge=2, left_current=1, right_edge=2, right_current=1)
    return render_template(
        'dash/clips/clips.html', 
        title='Dashboard - Clips', 
        clips=clips, 
        page=page, 
        pages=pages, 
        size=size, 
        order=order, 
        sort=sort, 
        search=search, 
        columns=columns,
        permissions=get_permissions()
    )

@bp.route('/dashboard/clips/<id>')
@login_required
@rank_required('SUPERADMIN', 'ADMIN', 'MODERATOR')
def dash_clips_view(id):
    current_clip = Clip.query.filter(Clip.id == id).first()
    if current_clip is None:
        return redirect(url_for('dash.dash_clips'))
    return render_template(
        'dash/clips/view_clip.html',
        title='Dashboard - Clip',
        clip=current_clip,
        embed_parent=EMBED_PARENT,
        permissions=get_permissions()
    )
    
@bp.route('/dashboard/clips/<id>/edit', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN', 'MODERATOR')
def dash_clips_edit(id):
    current_clip = Clip.query.filter(Clip.id == id).first()
    current_clip_info = []
    if current_clip != None:
        current_clip_info = [current_clip.title_override, 
                            current_clip.notes,
                            current_clip.category_id,
                            current_clip.status_id,
                            [theme.id for theme in current_clip.themes],
                            [subject.id for subject in current_clip.subjects],
                            current_clip.layout_id,
                            current_clip.is_available_in_clip_player]
        # populate the form with the existing data
        form = clipForm(title_override=current_clip.title_override, 
                        notes=current_clip.notes,
                        category=current_clip.category_id,
                        status=current_clip.status_id,
                        themes=[theme.id for theme in current_clip.themes],
                        subjects=[subject.id for subject in current_clip.subjects],
                        layout=current_clip.layout_id,
                        is_available_in_clip_player=current_clip.is_available_in_clip_player)
        form.category.choices = [('', '')] + [(c.id, c.name) for c in Category.query.order_by('id')]
        form.status.choices = [(st.id, st.name) for st in Status.query.order_by('id')]
        form.themes.choices = [(t.id, t.name) for t in Theme.query.order_by('id')]
        form.layout.choices = [('', '')] + [(l.id, l.name) for l in Layout.query.order_by('id')]
        form.subjects.choices = []
        form.subjects.option_attrs = {}

        for sc in SubjectCategory.query.order_by('id'):
            subjects = Subject.query.filter(Subject.category_id == sc.id).order_by('id').all()
            if not subjects:
                continue

            group_choices = []
            for su in subjects:
                group_choices.append((su.id, su.name))
                form.subjects.option_attrs[str(su.id)] = {
                    'data-subtext': su.subtext or '',
                    'data-tokens': su.keywords or ''
                }

            form.subjects.choices.append((sc.name, group_choices))
    else:
        return redirect(url_for('dash.dash_clips'))

    if request.method == 'GET':
        referrer = request.referrer
        if referrer and not referrer.endswith(request.path):
            session['edit_clip_referrer'] = referrer

    if request.method == 'POST':
        if form.cancel.data:
            referrer = session.pop('edit_clip_referrer', None)
            return redirect(referrer or url_for('dash.dash_clips'))
    if form.validate_on_submit():
        print(type(form.is_available_in_clip_player.data), form.is_available_in_clip_player.data)
        referrer = session.pop('edit_clip_referrer', None)
        form_info = [form.title_override.data, 
                     form.notes.data,
                     form.category.data,
                     form.status.data,
                     form.themes.data,
                     form.subjects.data,
                     form.layout.data,
                     form.is_available_in_clip_player.data] # list to compare with current_clip_info
        # if the form data hasn't changed, just redirect to previous page
        if form_info == current_clip_info:
            return redirect(referrer or url_for('dash.dash_clips'))
        # otherwise handle changes
        else:
            if current_clip.updated_by != int(current_user.id):
                curr_user = User.query.filter(User.id == current_user.id).first()
                curr_user.contributions += 1
                db.session.commit()
            # keep all clip mutations in one flush so audit logging creates a single update row.
            with db.session.no_autoflush:
                current_clip.title_override = form.title_override.data
                current_clip.notes = form.notes.data
                current_clip.category_id = form.category.data
                current_clip.status_id = form.status.data
                current_clip.themes = [Theme.query.get(theme_id) for theme_id in form.themes.data]
                current_clip.subjects = [Subject.query.get(subject_id) for subject_id in form.subjects.data]
                current_clip.layout_id = form.layout.data
                current_clip.is_available_in_clip_player = form.is_available_in_clip_player.data
                current_clip.updated_by = current_user.id
                current_clip.updated_at = datetime.now(timezone.utc)
            db.session.commit()

            return redirect(referrer or url_for('dash.dash_clips'))
    return render_template(
        'dash/clips/edit_clip.html', 
        title='Dashboard - Edit Clip', 
        form=form, 
        clip=current_clip, 
        embed_parent=EMBED_PARENT,
        permissions=get_permissions()
    )

@bp.route('/dashboard/clips/<id>/delete', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN')
def dash_clips_delete(id):
    clip = Clip.query.filter(Clip.id == id).first()
    if clip != None:
        form = deleteForm()
    else:
        return redirect(url_for('dash.dash_clips'))
    
    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_clips'))
    if form.validate_on_submit():
        # TODO: add more validation to prevent deletion of clips
        # if the entered name doesn't match the clip id, prompt an error
        if form.name.data != clip.twitch_id:
            flash('Entered name does not match!', 'form-error')
        # clip id confirmed, delete clip
        else:
            db.session.delete(clip)
            db.session.commit()
            return redirect(url_for('dash.dash_clips'))
    return render_template(
        'dash/clips/delete_clip.html', 
        title='Dashboard - Delete Clip', 
        form=form, 
        clip=clip
    )

@bp.route('/dashboard/clips/import', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN')
def dash_clips_import():
    broadcasters = db.session.query(Clip.broadcaster_id, Clip.broadcaster_name).distinct().all()
    categories = Category.query.order_by('name').all()
    statuses = Status.query.order_by('name').all()
    themes = Theme.query.order_by('name').all()
    subjects = Subject.query.order_by('name').all()
    layouts = Layout.query.order_by('name').all()
    return render_template(
        'dash/clips/import_clips.html', 
        title='Dashboard - Import Clips', 
        broadcasters=broadcasters,
        categories=categories,
        statuses=statuses,
        themes=themes,
        subjects=subjects,
        layouts=layouts
    )

@bp.route('/dashboard/clips/import/fetch', methods=['POST'])
@login_required
@rank_required('SUPERADMIN')
def dash_clips_import_fetch():
    """HTMX endpoint to fetch clips from Twitch API."""
    try:
        broadcaster_id = request.form.get('broadcaster_id')
        broadcaster_name = request.form.get('broadcaster_name')
        started_at = request.form.get('started_at')
        ended_at = request.form.get('ended_at')

        if broadcaster_name and not broadcaster_id:
            user_response = get_user_by_login(broadcaster_name)
            if 'error' in user_response:
                return render_template('dash/clips/import_clips_table.html', clips=[], error=user_response['error'])
            user_data = user_response.get('data', [])
            if not user_data:
                return render_template('dash/clips/import_clips_table.html', clips=[], error='No Twitch user found with that name')
            broadcaster_id = user_data[0]['id']
        
        if not broadcaster_id or not started_at:
            return render_template('dash/clips/import_clips_table.html', clips=[], error='Broadcaster ID and Start Date are required')
        
        # Parse RFC3339 format strings to datetime
        def parse_rfc3339(rfc3339_str):
            """Parse RFC3339 format string to datetime object."""
            if not rfc3339_str:
                return None
            try:
                # Replace Z with +00:00 for compatibility with fromisoformat
                normalized = rfc3339_str.replace('Z', '+00:00')
                return datetime.fromisoformat(normalized)
            except ValueError as e:
                raise ValueError(f'Invalid RFC3339 format: {rfc3339_str}')
        
        try:
            started_at = parse_rfc3339(started_at)
            if ended_at:
                ended_at = parse_rfc3339(ended_at)
        except ValueError as e:
            return render_template('dash/clips/import_clips_table.html', clips=[], error=str(e))
        
        # Fetch clips from Twitch API
        response = get_clips_by_broadcaster_id(broadcaster_id, started_at, ended_at)
        
        if 'error' in response:
            return render_template('dash/clips/import_clips_table.html', clips=[], error=response['error'])
        
        clips = response.get('data', [])
        
        # Filter out clips that already exist in the database
        existing_twitch_ids = {clip.twitch_id for clip in Clip.query.with_entities(Clip.twitch_id).all()}
        clips = [clip for clip in clips if clip['id'] not in existing_twitch_ids]
        
        # Convert datetime objects back to RFC3339 format for form data
        def to_rfc3339(dt):
            """Convert datetime to RFC3339 format string."""
            if not dt:
                return ''
            iso_str = dt.isoformat()
            # Replace +00:00 with Z for UTC times
            if iso_str.endswith('+00:00'):
                iso_str = iso_str[:-6] + 'Z'
            return iso_str
        
        return render_template(
            'dash/clips/import_clips_table.html', 
            clips=clips, 
            form_data={
                'broadcaster_id': broadcaster_id,
                'started_at': to_rfc3339(started_at),
                'ended_at': to_rfc3339(ended_at)
            }
        )
    except Exception as e:
        return render_template(
            'dash/clips/import_clips_table.html', 
            clips=[], 
            error=str(e)
        )

@bp.route('/dashboard/clips/import/submit', methods=['POST'])
@login_required
@rank_required('SUPERADMIN')
def dash_clips_import_submit():
    """Bulk import selected clips into the database."""
    def parse_rfc3339(rfc3339_str):
        """Parse RFC3339 format string to datetime object."""
        if not rfc3339_str:
            return None
        try:
            # Replace Z with +00:00 for compatibility with fromisoformat
            normalized = rfc3339_str.replace('Z', '+00:00')
            return datetime.fromisoformat(normalized)
        except ValueError as e:
            raise ValueError(f'Invalid RFC3339 format: {rfc3339_str}')
    
    try:
        selected_clip_ids = request.form.getlist('selected_clips')
        
        if not selected_clip_ids:
            flash('No clips selected for import', 'form-error')
            return redirect(url_for('dash.dash_clips_import'))
        
        # Get import options
        category_id = request.form.get('category_id')
        status_id = request.form.get('status_id')
        layout_id = request.form.get('layout_id')
        theme_ids_str = request.form.get('theme_ids', '')
        subject_ids_str = request.form.get('subject_ids', '')
        
        # Parse theme and subject IDs
        theme_ids = [int(id) for id in theme_ids_str.split(',') if id]
        subject_ids = [int(id) for id in subject_ids_str.split(',') if id]
        
        # Convert to None if empty strings
        category_id = int(category_id) if category_id else None
        status_id = int(status_id) if status_id else 1  # Default to "Unsorted" status
        layout_id = int(layout_id) if layout_id else None
        
        # Fetch full clip data for the selected IDs
        broadcaster_id = request.form.get('broadcaster_id')
        started_at = request.form.get('started_at')
        ended_at = request.form.get('ended_at')
        
        try:
            started_at = parse_rfc3339(started_at)
            if ended_at:
                ended_at = parse_rfc3339(ended_at)
        except ValueError as e:
            flash(f'Invalid date format: {str(e)}', 'form-error')
            return redirect(url_for('dash.dash_clips_import'))
        
        response = get_clips_by_broadcaster_id(broadcaster_id, started_at, ended_at)
        all_clips = response.get('data', [])
        
        # Filter to only selected clips
        selected_clips = [clip for clip in all_clips if clip['id'] in selected_clip_ids]
        
        users_to_add = []
        clips_to_add = []
        
        for clip in selected_clips:
            # Create user if doesn't exist
            existing_user = User.query.filter_by(twitch_id=clip['creator_id']).first()
            if not existing_user and not any(u.twitch_id == clip['creator_id'] for u in users_to_add):
                new_user = User(
                    twitch_id=clip['creator_id'],
                    display_name=clip['creator_name'] if clip['creator_name'] else f'User {clip["creator_id"]}'
                )
                users_to_add.append(new_user)
            
            # Create clip if doesn't already exist
            existing_clip = Clip.query.filter_by(twitch_id=clip['id']).first()
            if not existing_clip:
                new_clip = Clip(
                    twitch_id=clip['id'],
                    url=clip['url'],
                    embed_url=clip['embed_url'],
                    broadcaster_id=int(clip['broadcaster_id']),
                    broadcaster_name=clip['broadcaster_name'],
                    creator_id=int(clip['creator_id']),
                    creator_name=clip['creator_name'],
                    video_id=clip.get('video_id'),
                    game_id=clip.get('game_id'),
                    language=clip.get('language'),
                    title=clip['title'],
                    view_count=clip['view_count'],
                    created_at=clip['created_at'],
                    thumbnail_url=clip['thumbnail_url'],
                    duration=clip['duration'],
                    vod_offset=clip.get('vod_offset'),
                    is_featured=clip.get('is_featured', False),
                    status_id=status_id,
                    category_id=category_id,
                    layout_id=layout_id,
                    is_available_in_clip_player=is_available_in_clip_player(clip)
                )
                
                clips_to_add.append(new_clip)
        
        # Add users to database
        if users_to_add:
            db.session.add_all(users_to_add)
            db.session.flush()
        
        # Add clips to database
        if clips_to_add:
            db.session.add_all(clips_to_add)
            db.session.flush()
            
            # Apply themes and subjects to all added clips
            if theme_ids or subject_ids:
                for new_clip in clips_to_add:
                    if theme_ids:
                        themes = Theme.query.filter(Theme.id.in_(theme_ids)).all()
                        new_clip.themes = themes
                    if subject_ids:
                        subjects = Subject.query.filter(Subject.id.in_(subject_ids)).all()
                        new_clip.subjects = subjects
            
            db.session.commit()
            flash(f'Successfully imported {len(clips_to_add)} clip(s)', 'success')
        else:
            flash('No new clips to import', 'info')
        
        return redirect(url_for('dash.dash_clips_import'))
    except Exception as e:
        flash(f'Error importing clips: {str(e)}', 'error')
        return redirect(url_for('dash.dash_clips_import'))

# 
# 
# 
# 
# Users
# 
# 
# 
#
@bp.route('/dashboard/users/fill')
@login_required
@rank_required('SUPERADMIN')
def dash_users_fill():
    unique_creators = db.session.query(Clip.creator_id, Clip.creator_name).distinct().all()

    existing_ids = {user.twitch_id for user in User.query.with_entities(User.twitch_id).all()}

    users_to_add = []
    seen_ids = set()

    for creator_id, creator_name in unique_creators:
        if creator_id in existing_ids or creator_id in seen_ids:
            continue
        seen_ids.add(creator_id)
        new_user = User(
            twitch_id=creator_id,
            display_name=creator_name if creator_name else f'User {creator_id}'
        )
        users_to_add.append(new_user)

    if users_to_add:
        db.session.bulk_save_objects(users_to_add)
        db.session.commit()

    return render_template(
        'dash/users/users_fill.html',
        title='Dashboard - Fill Users',
        unique_creators=unique_creators,
        users_added=len(users_to_add)
    )

@bp.route('/dashboard/users')
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_users():
    filters = get_session_filters('users')
    page = get_value(request.args.get('page', type=int), filters.get('page') if filters else None, 1)
    size = get_value(request.args.get('size', type=int), filters.get('size') if filters else None, 20)
    order = get_value(request.args.get('order', type=str), filters.get('order') if filters else None, 'asc')
    sort = get_value(request.args.get('sort', type=str), filters.get('sort') if filters else None, 'id')
    search = get_value(request.args.get('search', type=str), filters.get('search') if filters else None, '')
    set_session_filters('users', page, size, order, sort, search)
    columns = {
        'id': 'ID',
        'twitch_id': 'Twitch ID',
        'display_name': 'Name',
        'contributions': 'Contributions',
        'clips': 'Clips',
        'notes': 'Notes',
        'rank': 'Rank',
        'login_enabled': 'Login Enabled',
        'last_verified': 'Last Login',
        'updated_by': 'Updated By',
        'updated_at': 'Updated At'
    }

    or_filters = [
        User.twitch_id.ilike(f'%{search}%'),
        User.display_name.ilike(f'%{search}%'),
        User.notes.ilike(f'%{search}%')
    ]
    
    # Make sure the sort input is valid
    if sort in columns.keys():
        # Sorting by clip count requires joining Clip and User tables
        if sort == 'clips':
            query = User.query.outerjoin(Clip, User.twitch_id == Clip.creator_id).group_by(User.twitch_id).filter(
                or_(*or_filters)
            ).order_by(db.func.count(Clip.id).desc() if order == 'desc' else db.func.count(Clip.id).asc())
        elif sort == 'rank':
            query = User.query.outerjoin(Rank, User.rank_id == Rank.id).filter(
                or_(*or_filters)
            ).order_by(Rank.id.desc() if order == 'desc' else Rank.id.asc())
        else:
            query = User.query.filter(
                or_(*or_filters)
            ).order_by(getattr(User, sort).desc() if order == 'desc' else getattr(User, sort).asc())
    else:
        # Default to sort by id
        query = User.query.filter(
            or_(*or_filters)
        ).order_by(User.id.desc() if order == 'desc' else User.id.asc())
    # Default to page 1 if page number isn't valid
    if page > math.ceil(query.count()/size) or page < 1:
        page = 1
    users = db.paginate(query, page=page, per_page=size, error_out=False)
    pages = users.iter_pages(left_edge=2, left_current=1, right_edge=2, right_current=1)
    
    return render_template(
        'dash/users/users.html',
        title='Dashboard - Users',
        users=users,
        page=page,
        pages=pages,
        size=size,
        order=order,
        sort=sort,
        search=search,
        columns=columns,
        permissions=get_permissions()
    )

@bp.route('/dashboard/users/<id>')
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_users_view(id):
    user = User.query.filter(User.id == id).first()
    if user == None:
        return redirect(url_for('dash.dash_users'))
    else:
        filters = get_session_filters('clips')
        page = get_value(request.args.get('page', type=int), filters.get('page') if filters else None, 1)
        size = get_value(request.args.get('size', type=int), filters.get('size') if filters else None, 20)
        order = get_value(request.args.get('order', type=str), filters.get('order') if filters else None, 'desc')
        sort = get_value(request.args.get('sort', type=str), filters.get('sort') if filters else None, 'id')
        search = get_value(request.args.get('search', type=str), filters.get('search') if filters else None, '')
        set_session_filters('clips', page, size, order, sort, search)
        columns = {
            'id': 'ID',
            'broadcaster_name': 'Broadcaster',
            'creator_name': 'Creator',
            'title': 'Title',
            'title_override': 'Title Override',
            'view_count': 'Views',
            'created_at': 'Created At',
            'duration': 'Duration',
            'notes': 'Notes',
            'is_available_in_clip_player': 'In Clip Player',
            'category': 'Category',
            'status': 'Status',
            'themes': 'Themes',
            'subjects': 'Subjects',
            'layout': 'Layout',
            'updated_by': 'Updated By',
            'updated_at': 'Updated At',
            'twitch_id': 'Twitch ID',
        }

        or_filters = [
            Clip.twitch_id.ilike(f'%{search}%'),
            Clip.broadcaster_name.ilike(f'%{search}%'),
            Clip.creator_name.ilike(f'%{search}%'),
            Clip.title.ilike(f'%{search}%'),
            Clip.title_override.ilike(f'%{search}%'),
            Clip.notes.ilike(f'%{search}%')
        ]

        # Make sure the sort input is valid
        if sort in columns.keys() and sort not in ['category', 'status', 'themes', 'subjects']:
            query = (
                Clip.query
                .join(Status, Clip.status_id == Status.id)
                .filter(Status.type != 'Hidden')
                .filter(
                    Clip.creator_id == user.twitch_id,
                    or_(*or_filters)
                )
                .order_by(getattr(Clip, sort).desc() if order == 'desc' else getattr(Clip, sort).asc())
            )
        else:
            # Default to sort by id
            query = (
                Clip.query
                .join(Status, Clip.status_id == Status.id)
                .filter(Status.type != 'Hidden')
                .filter(
                    Clip.creator_id == user.twitch_id,
                    or_(*or_filters)
                )
                .order_by(Clip.id.desc() if order == 'desc' else Clip.id.desc())
            )
        # Default to page 1 if page number isn't valid
        if page > math.ceil(query.count()/size) or page < 1:
            page = 1
        clips = db.paginate(query, page=page, per_page=size, error_out=False)
        pages = clips.iter_pages(left_edge=2, left_current=1, right_edge=2, right_current=1)
        return render_template(
            'dash/users/view_user.html',
            title='Dashboard - View User',
            user=user,
            clips=clips,
            page=page,
            pages=pages,
            size=size,
            order=order,
            sort=sort,
            search=search,
            columns=columns,
            permissions=get_permissions(),
            info_panel_blocked_items=['subjects', 'themes']
        )
        
@bp.route('/dashboard/users/<id>/edit', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_users_edit(id):
    curr_user = User.query.filter(User.id == id).first()
    curr_user_info = []
    if curr_user != None:
        curr_user_info = [curr_user.rank.id, curr_user.contributions, curr_user.login_enabled, curr_user.notes] # list to compare to for edits
        # populate the form with the existing data
        form = userForm(rank=curr_user.rank_id, contributions=curr_user.contributions, enabled=curr_user.login_enabled, notes=curr_user.notes)
        form.rank.choices = [(r.id, r.name) for r in Rank.query.order_by('id')]
    else:
        return redirect(url_for('dash.dash_users'))

    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_users'))
    if form.validate_on_submit():
        form_info = [form.rank.data, form.contributions.data, form.enabled.data, form.notes.data] # list to compare with curr_user_info
        # if the form data hasn't changed, just redirect to users page
        if form_info == curr_user_info:
            return redirect(url_for('dash.dash_users'))
        # otherwise handle changes
        else:
            curr_user.rank_id = form.rank.data
            curr_user.contributions = form.contributions.data
            curr_user.login_enabled = form.enabled.data
            curr_user.notes = form.notes.data
            curr_user.updated_by = current_user.id
            curr_user.updated_at = datetime.now(timezone.utc)
            db.session.commit()
            return redirect(url_for('dash.dash_users'))
    return render_template(
        'dash/users/edit_user.html',
        title='Dashboard - Edit User',
        form=form
    )

@bp.route('/dashboard/users/<id>/delete', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN')
def dash_users_delete(id):
    user = User.query.filter(User.id == id).first()
    if user != None:
        form = deleteForm()
    else:
        return redirect(url_for('dash.dash_users'))

    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_users'))
    if form.validate_on_submit():
        # if the entered name doesn't match the user name, prompt an error
        if form.name.data != user.display_name:
            flash('Entered name does not match!', 'form-error')
        # user name confirmed, delete user
        else:
            db.session.delete(user)
            db.session.commit()
            return redirect(url_for('dash.dash_users'))
    return render_template(
        'dash/users/delete_user.html',
        title='Dashboard - Delete User',
        form=form,
        user=user
    )

# 
# 
# 
# 
# Categories
# 
# 
# 
#
@bp.route('/dashboard/categories')
@login_required
@rank_required('SUPERADMIN', 'ADMIN', 'MODERATOR')
def dash_categories():
    filters = get_session_filters('categories')
    page = get_value(request.args.get('page', type=int), filters.get('page') if filters else None, 1)
    size = get_value(request.args.get('size', type=int), filters.get('size') if filters else None, 20)
    order = get_value(request.args.get('order', type=str), filters.get('order') if filters else None, 'asc')
    sort = get_value(request.args.get('sort', type=str), filters.get('sort') if filters else None, 'id')
    search = get_value(request.args.get('search', type=str), filters.get('search') if filters else None, '')
    set_session_filters('categories', page, size, order, sort, search)
    columns = {
        'id': 'ID',
        'name': 'Name',
        'clips': 'Clips',
        'notes': 'Notes',
        'created_by': 'Created By',
        'created_at': 'Created At',
        'updated_by': 'Updated By',
        'updated_at': 'Updated At'
    }

    or_filters = [
        Category.name.ilike(f'%{search}%'),
        Category.notes.ilike(f'%{search}%')
    ]

    # Make sure the sort input is valid
    if sort in columns.keys():
        # Sorting by clip count requires joining Clip and Category tables
        if sort == 'clips':
            query = Category.query.outerjoin(Clip, Category.id == Clip.category_id).group_by(Category.id).filter(
                or_(*or_filters)
            ).order_by(db.func.count(Clip.id).desc() if order == 'desc' else db.func.count(Clip.id).asc())
        else:
            query = Category.query.filter(
                or_(*or_filters)
            ).order_by(getattr(Category, sort).desc() if order == 'desc' else getattr(Category, sort).asc())
    else:
        # Default to sort by id
        query = Category.query.filter(
            or_(*or_filters)
        ).order_by(Category.id.desc() if order == 'desc' else Category.id.asc())
    # Default to page 1 if page number isn't valid
    if page > math.ceil(query.count()/size) or page < 1:
        page = 1
    categories = db.paginate(query, page=page, per_page=size, error_out=False)
    pages = categories.iter_pages(left_edge=2, left_current=1, right_edge=2, right_current=1)
    
    return render_template(
        'dash/categories/categories.html',
        title='Dashboard - Categories',
        categories=categories,
        page=page,
        pages=pages,
        size=size,
        order=order,
        sort=sort,
        search=search,
        columns=columns,
        permissions=get_permissions()
    )

@bp.route('/dashboard/categories/<id>')
@login_required
@rank_required('SUPERADMIN', 'ADMIN', 'MODERATOR')
def dash_categories_view(id):
    category = Category.query.filter(Category.id == id).first()
    if category == None:
        return redirect(url_for('dash.dash_categories'))
    else:
        filters = get_session_filters('clips')
        page = get_value(request.args.get('page', type=int), filters.get('page') if filters else None, 1)
        size = get_value(request.args.get('size', type=int), filters.get('size') if filters else None, 20)
        order = get_value(request.args.get('order', type=str), filters.get('order') if filters else None, 'desc')
        sort = get_value(request.args.get('sort', type=str), filters.get('sort') if filters else None, 'id')
        search = get_value(request.args.get('search', type=str), filters.get('search') if filters else None, '')
        set_session_filters('clips', page, size, order, sort, search)
        columns = {
            'id': 'ID',
            'broadcaster_name': 'Broadcaster',
            'creator_name': 'Creator',
            'title': 'Title',
            'title_override': 'Title Override',
            'view_count': 'Views',
            'created_at': 'Created At',
            'duration': 'Duration',
            'notes': 'Notes',
            'is_available_in_clip_player': 'In Clip Player',
            'category': 'Category',
            'status': 'Status',
            'themes': 'Themes',
            'subjects': 'Subjects',
            'layout': 'Layout',
            'updated_by': 'Updated By',
            'updated_at': 'Updated At',
            'twitch_id': 'Twitch ID',
        }

        or_filters = [
            Clip.twitch_id.ilike(f'%{search}%'),
            Clip.broadcaster_name.ilike(f'%{search}%'),
            Clip.creator_name.ilike(f'%{search}%'),
            Clip.title.ilike(f'%{search}%'),
            Clip.title_override.ilike(f'%{search}%'),
            Clip.notes.ilike(f'%{search}%')
        ]

        # Make sure the sort input is valid
        if sort in columns.keys() and sort not in ['category', 'status', 'themes', 'subjects']:
            query = (
                Clip.query
                .join(Status, Clip.status_id == Status.id)
                .filter(
                    Status.type != 'Hidden',
                    Clip.category_id == category.id,
                    or_(*or_filters)
                )
                .order_by(getattr(Clip, sort).desc() if order == 'desc' else getattr(Clip, sort).asc())
            )
        else:
            # Default to sort by id
            query = (
                Clip.query
                .join(Status, Clip.status_id == Status.id)
                .filter(
                    Status.type != 'Hidden',
                    Clip.category_id == category.id,
                    or_(*or_filters)
                )
                .order_by(Clip.id.desc() if order == 'desc' else Clip.id.desc())
            )
        # Default to page 1 if page number isn't valid
        if page > math.ceil(query.count()/size) or page < 1:
            page = 1
        clips = db.paginate(query, page=page, per_page=size, error_out=False)
        pages = clips.iter_pages(left_edge=2, left_current=1, right_edge=2, right_current=1)
        return render_template(
            'dash/categories/view_category.html',
            title='Dashboard - View Category',
            category=category,
            clips=clips,
            page=page,
            pages=pages,
            size=size,
            order=order,
            sort=sort,
            search=search,
            columns=columns,
            permissions=get_permissions()
        )

@bp.route('/dashboard/categories/create', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_categories_create():
    form = categoryForm()
    
    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_categories'))
    if form.validate_on_submit():
        category = Category.query.filter(Category.name.ilike(form.name.data)).first()
        # category doesn't already exist, create it
        if category is None:
            category = Category(name=form.name.data,
                                notes=form.notes.data,
                                created_at=datetime.now(timezone.utc),
                                updated_at=datetime.now(timezone.utc),
                                created_by=current_user.id,
                                updated_by=current_user.id)
            db.session.add(category)
            db.session.commit()
            return redirect(url_for('dash.dash_categories'))
        # category already exists, prompt name change
        else:
            flash('Name must be unique!', 'form-error')
    return render_template(
        'dash/categories/create_category.html',
        title='Dashboard - Create Category',
        form=form
    )
    
@bp.route('/dashboard/categories/<id>/edit', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_categories_edit(id):
    current_category = Category.query.filter(Category.id == id).first()
    current_category_info = []
    if current_category != None:
        current_category_info = [current_category.name, current_category.notes] # list to compare to for edits
        # populate the form with the existing data
        form = categoryForm(name=current_category.name, notes=current_category.notes)
    else:
        return redirect(url_for('dash.dash_categories'))

    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_categories'))
    if form.validate_on_submit():
        form_info = [form.name.data, form.notes.data] # list to compare with current_category_info
        # if the form data hasn't changed, just redirect to categories page
        if form_info == current_category_info:
            return redirect(url_for('dash.dash_categories'))
        # otherwise handle changes
        else:
            category = Category.query.filter(Category.name.ilike(form.name.data)).first()
            # category doesn't already exist or is the current category, allow edit
            if category is None or category.name == current_category.name:
                current_category.name = form.name.data
                current_category.notes = form.notes.data
                current_category.updated_by = current_user.id
                current_category.updated_at = datetime.now(timezone.utc)
                db.session.commit()
                return redirect(url_for('dash.dash_categories'))
            # category already exists, prompt name change
            else:
                flash('Name must be unique!', 'form-error')
    return render_template(
        'dash/categories/edit_category.html',
        title='Dashboard - Edit Category',
        form=form
    )

@bp.route('/dashboard/categories/<id>/delete', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_categories_delete(id):
    category = Category.query.filter(Category.id == id).first()
    if category != None:
        if len(category.clips) > 0:
            # Don't allow deletion of categories with clips assigned
            return redirect(url_for('dash.dash_categories'))
        form = deleteForm()
    else:
        return redirect(url_for('dash.dash_categories'))

    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_categories'))
    if form.validate_on_submit():
        # if the entered name doesn't match the category name, prompt an error
        if form.name.data != category.name:
            flash('Entered name does not match!', 'form-error')
        # category name confirmed, delete category
        else:
            db.session.delete(category)
            db.session.commit()
            return redirect(url_for('dash.dash_categories'))
    return render_template(
        'dash/categories/delete_category.html',
        title='Dashboard - Delete Category',
        form=form,
        category=category
    )

# 
# 
# 
# 
# Themes
# 
# 
# 
#
@bp.route('/dashboard/themes')
@login_required
@rank_required('SUPERADMIN', 'ADMIN', 'MODERATOR')
def dash_themes():
    filters = get_session_filters('themes')
    page = get_value(request.args.get('page', type=int), filters.get('page') if filters else None, 1)
    size = get_value(request.args.get('size', type=int), filters.get('size') if filters else None, 20)
    order = get_value(request.args.get('order', type=str), filters.get('order') if filters else None, 'asc')
    sort = get_value(request.args.get('sort', type=str), filters.get('sort') if filters else None, 'id')
    search = get_value(request.args.get('search', type=str), filters.get('search') if filters else None, '')
    set_session_filters('themes', page, size, order, sort, search)
    columns = {
        'id': 'ID',
        'name': 'Name',
        'clips': 'Clips',
        'notes': 'Notes',
        'created_by': 'Created By',
        'created_at': 'Created At',
        'updated_by': 'Updated By',
        'updated_at': 'Updated At'
    }

    or_filters = [
        Theme.name.ilike(f'%{search}%'),
        Theme.notes.ilike(f'%{search}%')
    ]

    # Make sure the sort input is valid
    if sort in columns.keys():
        # Sorting by clip count requires joining Clip and Theme tables
        if sort == 'clips':
            query = Theme.query.outerjoin(clip_themes, Theme.id == clip_themes.c.theme_id).outerjoin(Clip, Clip.id == clip_themes.c.clip_id).group_by(Theme.id).filter(
                or_(*or_filters)
            ).order_by(db.func.count(Clip.id).desc() if order == 'desc' else db.func.count(Clip.id).asc())
        else:
            query = Theme.query.filter(
                or_(*or_filters)
            ).order_by(getattr(Theme, sort).desc() if order == 'desc' else getattr(Theme, sort).asc())
    else:
        # Default to sort by id
        query = Theme.query.filter(
            or_(*or_filters)
        ).order_by(Theme.id.desc() if order == 'desc' else Theme.id.asc())
    # Default to page 1 if page number isn't valid
    if page > math.ceil(query.count()/size) or page < 1:
        page = 1
    themes = db.paginate(query, page=page, per_page=size, error_out=False)
    pages = themes.iter_pages(left_edge=2, left_current=1, right_edge=2, right_current=1)
    
    return render_template(
        'dash/themes/themes.html',
        title='Dashboard - Themes',
        themes=themes,
        page=page,
        pages=pages,
        size=size,
        order=order,
        sort=sort,
        search=search,
        columns=columns,
        permissions=get_permissions()
    )

@bp.route('/dashboard/themes/<id>')
@login_required
@rank_required('SUPERADMIN', 'ADMIN', 'MODERATOR')
def dash_themes_view(id):
    theme = Theme.query.filter(Theme.id == id).first()
    if theme == None:
        return redirect(url_for('dash.dash_themes'))
    else:
        filters = get_session_filters('clips')
        page = get_value(request.args.get('page', type=int), filters.get('page') if filters else None, 1)
        size = get_value(request.args.get('size', type=int), filters.get('size') if filters else None, 20)
        order = get_value(request.args.get('order', type=str), filters.get('order') if filters else None, 'desc')
        sort = get_value(request.args.get('sort', type=str), filters.get('sort') if filters else None, 'id')
        search = get_value(request.args.get('search', type=str), filters.get('search') if filters else None, '')
        set_session_filters('clips', page, size, order, sort, search)
        columns = {
            'id': 'ID',
            'broadcaster_name': 'Broadcaster',
            'creator_name': 'Creator',
            'title': 'Title',
            'title_override': 'Title Override',
            'view_count': 'Views',
            'created_at': 'Created At',
            'duration': 'Duration',
            'notes': 'Notes',
            'is_available_in_clip_player': 'In Clip Player',
            'category': 'Category',
            'status': 'Status',
            'themes': 'Themes',
            'subjects': 'Subjects',
            'layout': 'Layout',
            'updated_by': 'Updated By',
            'updated_at': 'Updated At',
            'twitch_id': 'Twitch ID',
        }

        or_filters = [
            Clip.twitch_id.ilike(f'%{search}%'),
            Clip.broadcaster_name.ilike(f'%{search}%'),
            Clip.creator_name.ilike(f'%{search}%'),
            Clip.title.ilike(f'%{search}%'),
            Clip.title_override.ilike(f'%{search}%'),
            Clip.notes.ilike(f'%{search}%')
        ]

        # Make sure the sort input is valid
        if sort in columns.keys() and sort not in ['category', 'status', 'themes', 'subjects']:
            query = (
                Clip.query
                .join(Status, Clip.status_id == Status.id)
                .filter(
                    Status.type != 'Hidden',
                    Clip.themes.any(Theme.id == theme.id),
                    or_(*or_filters)
                )
                .order_by(getattr(Clip, sort).desc() if order == 'desc' else getattr(Clip, sort).asc())
            )
        else:
            # Default to sort by id
            query = (
                Clip.query
                .join(Status, Clip.status_id == Status.id)
                .filter(
                    Status.type != 'Hidden',
                    Clip.themes.any(Theme.id == theme.id),
                    or_(*or_filters)
                )
                .order_by(Clip.id.desc() if order == 'desc' else Clip.id.desc())
            )
        # Default to page 1 if page number isn't valid
        if page > math.ceil(query.count()/size) or page < 1:
            page = 1
        clips = db.paginate(query, page=page, per_page=size, error_out=False)
        pages = clips.iter_pages(left_edge=2, left_current=1, right_edge=2, right_current=1)
        return render_template(
            'dash/themes/view_theme.html',
            title='Dashboard - View Theme',
            theme=theme,
            clips=clips,
            page=page,
            pages=pages,
            size=size,
            order=order,
            sort=sort,
            search=search,
            columns=columns,
            permissions=get_permissions()
        )

@bp.route('/dashboard/themes/create', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_themes_create():
    form = themeForm()
    
    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_themes'))
    if form.validate_on_submit():
        theme = Theme.query.filter(Theme.name.ilike(form.name.data)).first()
        # theme doesn't already exist, create it
        if theme is None:
            theme = Theme(name=form.name.data,
                                notes=form.notes.data,
                                created_at=datetime.now(timezone.utc),
                                updated_at=datetime.now(timezone.utc),
                                created_by=current_user.id,
                                updated_by=current_user.id)
            db.session.add(theme)
            db.session.commit()
            return redirect(url_for('dash.dash_themes'))
        # theme already exists, prompt name change
        else:
            flash('Name must be unique!', 'form-error')
    return render_template(
        'dash/themes/create_theme.html',
        title='Dashboard - Create Theme',
        form=form
    )
    
@bp.route('/dashboard/themes/<id>/edit', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_themes_edit(id):
    current_theme = Theme.query.filter(Theme.id == id).first()
    current_theme_info = []
    if current_theme != None:
        current_theme_info = [current_theme.name, current_theme.notes] # list to compare to for edits
        # populate the form with the existing data
        form = themeForm(name=current_theme.name, notes=current_theme.notes)
    else:
        return redirect(url_for('dash.dash_themes'))

    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_themes'))
    if form.validate_on_submit():
        form_info = [form.name.data, form.notes.data] # list to compare with current_theme_info
        # if the form data hasn't changed, just redirect to themes page
        if form_info == current_theme_info:
            return redirect(url_for('dash.dash_themes'))
        # otherwise handle changes
        else:
            theme = Theme.query.filter(Theme.name.ilike(form.name.data)).first()
            # theme doesn't already exist or is the current theme, allow edit
            if theme is None or theme.name == current_theme.name:
                current_theme.name = form.name.data
                current_theme.notes = form.notes.data
                current_theme.updated_at = datetime.now(timezone.utc)
                current_theme.updated_by = current_user.id
                db.session.commit()
                return redirect(url_for('dash.dash_themes'))
            # theme already exists, prompt name change
            else:
                flash('Name must be unique!', 'form-error')
    return render_template(
        'dash/themes/edit_theme.html',
        title='Dashboard - Edit Theme',
        form=form
    )

@bp.route('/dashboard/themes/<id>/delete', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_themes_delete(id):
    theme = Theme.query.filter(Theme.id == id).first()
    if theme != None:
        if len(theme.clips) > 0:
            # Don't allow deletion of themes with clips assigned
            return redirect(url_for('dash.dash_themes'))
        form = deleteForm()
    else:
        return redirect(url_for('dash.dash_themes'))

    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_themes'))
    if form.validate_on_submit():
        # if the entered name doesn't match the theme name, prompt an error
        if form.name.data != theme.name:
            flash('Entered name does not match!', 'form-error')
        # theme name confirmed, delete theme
        else:
            db.session.delete(theme)
            db.session.commit()
            return redirect(url_for('dash.dash_themes'))
    return render_template(
        'dash/themes/delete_theme.html',
        title='Dashboard - Delete Theme',
        form=form,
        theme=theme
    )
    
# 
# 
# 
# 
# Subjects
# 
# 
# 
#
@bp.route('/dashboard/subjects')
@login_required
@rank_required('SUPERADMIN', 'ADMIN', 'MODERATOR')
def dash_subjects():
    filters = get_session_filters('subjects')
    page = get_value(request.args.get('page', type=int), filters.get('page') if filters else None, 1)
    size = get_value(request.args.get('size', type=int), filters.get('size') if filters else None, 20)
    order = get_value(request.args.get('order', type=str), filters.get('order') if filters else None, 'asc')
    sort = get_value(request.args.get('sort', type=str), filters.get('sort') if filters else None, 'id')
    search = get_value(request.args.get('search', type=str), filters.get('search') if filters else None, '')
    set_session_filters('subjects', page, size, order, sort, search)
    columns = {
        'id': 'ID',
        'name': 'Name',
        'category_id': 'Category',
        'clips': 'Clips',
        'subtext': 'Subtext',
        'keywords': 'Keywords',
        'notes': 'Notes',
        'public': 'Public',
        'created_by': 'Created By',
        'created_at': 'Created At',
        'updated_by': 'Updated By',
        'updated_at': 'Updated At'
    }

    or_filters = [
        Subject.name.ilike(f'%{search}%'),
        Subject.subtext.ilike(f'%{search}%'),
        Subject.keywords.ilike(f'%{search}%'),
        Subject.notes.ilike(f'%{search}%')
    ]

    # Make sure the sort input is valid
    if sort in columns.keys():
        # Sorting by clip count requires joining Clip and Subject tables
        if sort == 'clips':
            query = Subject.query.outerjoin(clip_subjects, Subject.id == clip_subjects.c.subject_id).outerjoin(Clip, Clip.id == clip_subjects.c.clip_id).group_by(Subject.id).filter(
                or_(*or_filters)
            ).order_by(db.func.count(Clip.id).desc() if order == 'desc' else db.func.count(Clip.id).asc())
        else:
            query = Subject.query.filter(
                or_(*or_filters)
            ).order_by(getattr(Subject, sort).desc() if order == 'desc' else getattr(Subject, sort).asc())
    else:
        # Default to sort by id
        query = Subject.query.filter(
            or_(*or_filters)
        ).order_by(Subject.id.desc() if order == 'desc' else Subject.id.asc())
    # Default to page 1 if page number isn't valid
    if page > math.ceil(query.count()/size) or page < 1:
        page = 1
    subjects = db.paginate(query, page=page, per_page=size, error_out=False)
    pages = subjects.iter_pages(left_edge=2, left_current=1, right_edge=2, right_current=1)
    
    return render_template(
        'dash/subjects/subjects.html',
        title='Dashboard - Subjects',
        subjects=subjects,
        page=page,
        pages=pages,
        size=size,
        order=order,
        sort=sort,
        search=search,
        columns=columns,
        permissions=get_permissions()
    )

@bp.route('/dashboard/subjects/<id>')
@login_required
@rank_required('SUPERADMIN', 'ADMIN', 'MODERATOR')
def dash_subjects_view(id):
    subject = Subject.query.filter(Subject.id == id).first()
    if subject == None:
        return redirect(url_for('dash.dash_subjects'))
    else:
        filters = get_session_filters('clips')
        page = get_value(request.args.get('page', type=int), filters.get('page') if filters else None, 1)
        size = get_value(request.args.get('size', type=int), filters.get('size') if filters else None, 20)
        order = get_value(request.args.get('order', type=str), filters.get('order') if filters else None, 'desc')
        sort = get_value(request.args.get('sort', type=str), filters.get('sort') if filters else None, 'id')
        search = get_value(request.args.get('search', type=str), filters.get('search') if filters else None, '')
        set_session_filters('clips', page, size, order, sort, search)
        columns = {
            'id': 'ID',
            'broadcaster_name': 'Broadcaster',
            'creator_name': 'Creator',
            'title': 'Title',
            'title_override': 'Title Override',
            'view_count': 'Views',
            'created_at': 'Created At',
            'duration': 'Duration',
            'notes': 'Notes',
            'is_available_in_clip_player': 'In Clip Player',
            'category': 'Category',
            'status': 'Status',
            'themes': 'Themes',
            'subjects': 'Subjects',
            'layout': 'Layout',
            'updated_by': 'Updated By',
            'updated_at': 'Updated At',
            'twitch_id': 'Twitch ID',
        }

        or_filters = [
            Clip.twitch_id.ilike(f'%{search}%'),
            Clip.broadcaster_name.ilike(f'%{search}%'),
            Clip.creator_name.ilike(f'%{search}%'),
            Clip.title.ilike(f'%{search}%'),
            Clip.title_override.ilike(f'%{search}%'),
            Clip.notes.ilike(f'%{search}%')
        ]

        # Make sure the sort input is valid
        if sort in columns.keys() and sort not in ['category', 'status', 'themes', 'subjects']:
            query = (
                Clip.query
                .join(Status, Clip.status_id == Status.id)
                .filter(
                    Status.type != 'Hidden',
                    Clip.subjects.any(Subject.id == subject.id),
                    or_(*or_filters)
                )
                .order_by(getattr(Clip, sort).desc() if order == 'desc' else getattr(Clip, sort).asc())
            )
        else:
            # Default to sort by id
            query = (
                Clip.query
                .join(Status, Clip.status_id == Status.id)
                .filter(
                    Status.type != 'Hidden',
                    Clip.subjects.any(Subject.id == subject.id),
                    or_(*or_filters)
                )
                .order_by(Clip.id.desc() if order == 'desc' else Clip.id.desc())
            )
        # Default to page 1 if page number isn't valid
        if page > math.ceil(query.count()/size) or page < 1:
            page = 1
        clips = db.paginate(query, page=page, per_page=size, error_out=False)
        pages = clips.iter_pages(left_edge=2, left_current=1, right_edge=2, right_current=1)
        return render_template(
            'dash/subjects/view_subject.html',
            title='Dashboard - View Subject',
            subject=subject,
            clips=clips,
            page=page,
            pages=pages,
            size=size,
            order=order,
            sort=sort,
            search=search,
            columns=columns,
            permissions=get_permissions()
        )

@bp.route('/dashboard/subjects/create', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_subjects_create():
    form = subjectForm()
    form.category.choices = [(c.id, c.name) for c in SubjectCategory.query.order_by('id')]
    if request.method == 'GET':
        category_id = request.args.get('category', type=int)
        if category_id is not None and any(category_id == choice[0] for choice in form.category.choices):
            form.category.data = category_id
    
    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_subjects'))
    if form.validate_on_submit():
        subject = Subject.query.filter(Subject.name.ilike(form.name.data)).first()
        # subject doesn't already exist, create it
        if subject is None:
            subject = Subject(name=form.name.data,
                            category_id=form.category.data,
                            subtext=form.subtext.data,
                            public=form.public.data,
                            keywords=form.keywords.data,
                            notes=form.notes.data,
                            created_at=datetime.now(timezone.utc),
                            updated_at=datetime.now(timezone.utc),
                            created_by=current_user.id,
                            updated_by=current_user.id)
            db.session.add(subject)
            db.session.commit()
            return redirect(url_for('dash.dash_subjects'))
        # subject already exists, prompt name change
        else:
            flash('Name must be unique!', 'form-error')
    return render_template(
        'dash/subjects/create_subject.html',
        title='Dashboard - Create Subject',
        form=form
    )
    
@bp.route('/dashboard/subjects/<id>/edit', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_subjects_edit(id):
    current_subject = Subject.query.filter(Subject.id == id).first()
    current_subject_info = []
    if current_subject != None:
        current_subject_info = [current_subject.name, current_subject.category_id, current_subject.subtext, current_subject.keywords, current_subject.public, current_subject.notes] # list to compare to for edits
        # populate the form with the existing data
        form = subjectForm(name=current_subject.name,
                            category=current_subject.category_id,
                            subtext=current_subject.subtext,
                            keywords=current_subject.keywords,
                            public=current_subject.public,
                            notes=current_subject.notes)
        form.category.choices = [(c.id, c.name) for c in SubjectCategory.query.order_by('id')]
    else:
        return redirect(url_for('dash.dash_subjects'))

    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_subjects'))
    if form.validate_on_submit():
        form_info = [form.name.data, form.category.data, form.subtext.data, form.keywords.data, form.public.data, form.notes.data] # list to compare with current_subject_info
        # if the form data hasn't changed, just redirect to subjects page
        if form_info == current_subject_info:
            return redirect(url_for('dash.dash_subjects'))
        # otherwise handle changes
        else:
            subject = Subject.query.filter(Subject.name.ilike(form.name.data)).first()
            # subject doesn't already exist or is the current subject, allow edit
            if subject is None or subject.name == current_subject.name:
                current_subject.name = form.name.data
                current_subject.category_id = form.category.data
                current_subject.subtext = form.subtext.data
                current_subject.keywords = form.keywords.data
                current_subject.public = form.public.data
                current_subject.notes = form.notes.data
                current_subject.updated_at = datetime.now(timezone.utc)
                current_subject.updated_by = current_user.id
                db.session.commit()
                return redirect(url_for('dash.dash_subjects'))
            # subject already exists, prompt name change
            else:
                flash('Name must be unique!', 'form-error')
    return render_template(
        'dash/subjects/edit_subject.html',
        title='Dashboard - Edit Subject',
        form=form
    )

@bp.route('/dashboard/subjects/<id>/delete', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_subjects_delete(id):
    subject = Subject.query.filter(Subject.id == id).first()
    if subject != None:
        if len(subject.clips) > 0:
            # Don't allow deletion of subjects with clips assigned
            return redirect(url_for('dash.dash_subjects'))
        form = deleteForm()
    else:
        return redirect(url_for('dash.dash_subjects'))

    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_subjects'))
    if form.validate_on_submit():
        # if the entered name doesn't match the subject name, prompt an error
        if form.name.data != subject.name:
            flash('Entered name does not match!', 'form-error')
        # subject name confirmed, delete subject
        else:
            db.session.delete(subject)
            db.session.commit()
            return redirect(url_for('dash.dash_subjects'))
    return render_template(
        'dash/subjects/delete_subject.html',
        title='Dashboard - Delete Subject',
        form=form,
        subject=subject
    )

# 
# 
# 
# 
# Subject Categories
# 
# 
# 
#
@bp.route('/dashboard/subject_categories')
@login_required
@rank_required('SUPERADMIN', 'ADMIN', 'MODERATOR')
def dash_subject_categories():
    filters = get_session_filters('subject_categories')
    page = get_value(request.args.get('page', type=int), filters.get('page') if filters else None, 1)
    size = get_value(request.args.get('size', type=int), filters.get('size') if filters else None, 20)
    order = get_value(request.args.get('order', type=str), filters.get('order') if filters else None, 'asc')
    sort = get_value(request.args.get('sort', type=str), filters.get('sort') if filters else None, 'id')
    search = get_value(request.args.get('search', type=str), filters.get('search') if filters else None, '')
    set_session_filters('subject_categories', page, size, order, sort, search)
    columns = {
        'id': 'ID',
        'name': 'Name',
        'subjects': 'Subjects',
        'notes': 'Notes',
        'created_by': 'Created By',
        'created_at': 'Created At',
        'updated_by': 'Updated By',
        'updated_at': 'Updated At'
    }

    or_filters = [
        SubjectCategory.name.ilike(f'%{search}%'),
        SubjectCategory.notes.ilike(f'%{search}%')
    ]
    
    # Make sure the sort input is valid
    if sort in columns.keys():
        # Sorting by subject count requires joining Subject and SubjectCategory tables
        if sort == 'subjects':
            query = SubjectCategory.query.outerjoin(Subject, SubjectCategory.id == Subject.category_id).group_by(SubjectCategory.id).filter(
                or_(*or_filters)
            ).order_by(db.func.count(Subject.id).desc() if order == 'desc' else db.func.count(Subject.id).asc())
        else:
            query = SubjectCategory.query.filter(
                or_(*or_filters)
            ).order_by(getattr(SubjectCategory, sort).desc() if order == 'desc' else getattr(SubjectCategory, sort).asc())
    else:
        # Default to sort by id
        query = SubjectCategory.query.filter(
            or_(*or_filters)
        ).order_by(SubjectCategory.id.desc() if order == 'desc' else SubjectCategory.id.asc())
    # Default to page 1 if page number isn't valid
    if page > math.ceil(query.count()/size) or page < 1:
        page = 1
    subject_categories = db.paginate(query, page=page, per_page=size, error_out=False)
    pages = subject_categories.iter_pages(left_edge=2, left_current=1, right_edge=2, right_current=1)
    
    return render_template(
        'dash/subject_categories/subject_categories.html',
        title='Dashboard - Subject Categories',
        subject_categories=subject_categories,
        page=page,
        pages=pages,
        size=size,
        order=order,
        sort=sort,
        search=search,
        columns=columns,
        permissions=get_permissions()
    )

@bp.route('/dashboard/subject_categories/<id>')
@login_required
@rank_required('SUPERADMIN', 'ADMIN', 'MODERATOR')
def dash_subject_categories_view(id):
    filters = get_session_filters('subjects')
    page = get_value(request.args.get('page', type=int), filters.get('page') if filters else None, 1)
    size = get_value(request.args.get('size', type=int), filters.get('size') if filters else None, 20)
    order = get_value(request.args.get('order', type=str), filters.get('order') if filters else None, 'asc')
    sort = get_value(request.args.get('sort', type=str), filters.get('sort') if filters else None, 'id')
    search = get_value(request.args.get('search', type=str), filters.get('search') if filters else None, '')
    set_session_filters('subjects', page, size, order, sort, search)
    columns = {
        'id': 'ID',
        'name': 'Name',
        'category_id': 'Category',
        'clips': 'Clips',
        'subtext': 'Subtext',
        'keywords': 'Keywords',
        'notes': 'Notes',
        'public': 'Public',
        'created_by': 'Created By',
        'created_at': 'Created At',
        'updated_by': 'Updated By',
        'updated_at': 'Updated At'
    }
    subject_category = SubjectCategory.query.filter(SubjectCategory.id == id).first()
    if subject_category is None:
        return redirect(url_for('dash.dash_subject_categories'))

    or_filters = [
        Subject.name.ilike(f'%{search}%'),
        Subject.subtext.ilike(f'%{search}%'),
        Subject.keywords.ilike(f'%{search}%'),
        Subject.notes.ilike(f'%{search}%')
    ]

    # Make sure the sort input is valid
    if sort in columns.keys():
        # Sorting by clip count requires joining Clip and Subject tables
        if sort == 'clips':
            query = Subject.query.outerjoin(clip_subjects, Subject.id == clip_subjects.c.subject_id).outerjoin(Clip, Clip.id == clip_subjects.c.clip_id).group_by(Subject.id).filter(
                Subject.category_id == subject_category.id,
                or_(*or_filters)
            ).order_by(db.func.count(Clip.id).desc() if order == 'desc' else db.func.count(Clip.id).asc())
        else:
            query = Subject.query.filter(
                Subject.category_id == subject_category.id,
                or_(*or_filters)
            ).order_by(getattr(Subject, sort).desc() if order == 'desc' else getattr(Subject, sort).asc())
    else:
        # Default to sort by id
        query = Subject.query.filter(
            Subject.category_id == subject_category.id,
            or_(*or_filters)
        ).order_by(Subject.id.desc() if order == 'desc' else Subject.id.asc())

    # Default to page 1 if page number isn't valid
    if page > math.ceil(query.count()/size) or page < 1:
        page = 1
    subjects = db.paginate(query, page=page, per_page=size, error_out=False)
    pages = subjects.iter_pages(left_edge=2, left_current=1, right_edge=2, right_current=1)

    return render_template(
        'dash/subject_categories/view_subject_category.html',
        title=f'{subject_category.name} - Dashboard',
        subject_category=subject_category,
        subjects=subjects,
        page=page,
        pages=pages,
        size=size,
        order=order,
        sort=sort,
        search=search,
        columns=columns,
        permissions=get_permissions(),
        info_panel_blocked_items=['subjects']
    )

@bp.route('/dashboard/subject_categories/create', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_subject_categories_create():
    form = subjectCategoryForm()
    
    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_subject_categories'))
    if form.validate_on_submit():
        subject_category = SubjectCategory.query.filter(SubjectCategory.name.ilike(form.name.data)).first()
        # subject category doesn't already exist, create it
        if subject_category is None:
            subject_category = SubjectCategory(name=form.name.data,
                                                notes=form.notes.data,
                                                created_at=datetime.now(timezone.utc),
                                                updated_at=datetime.now(timezone.utc),
                                                created_by=current_user.id,
                                                updated_by=current_user.id)
            db.session.add(subject_category)
            db.session.commit()
            return redirect(url_for('dash.dash_subject_categories'))
        # subject category already exists, prompt name change
        else:
            flash('Name must be unique!', 'form-error')
    return render_template(
        'dash/subject_categories/create_subject_category.html',
        title='Dashboard - Create Subject Category',
        form=form
    )
    
@bp.route('/dashboard/subject_categories/<id>/edit', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_subject_categories_edit(id):
    current_subject_category = SubjectCategory.query.filter(SubjectCategory.id == id).first()
    current_subject_category_info = []
    if current_subject_category != None:
        current_subject_category_info = [current_subject_category.name, current_subject_category.notes] # list to compare to for edits
        # populate the form with the existing data
        form = subjectCategoryForm(name=current_subject_category.name,
                                    notes=current_subject_category.notes)
    else:
        return redirect(url_for('dash.dash_subject_categories'))

    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_subject_categories'))
    if form.validate_on_submit():
        form_info = [form.name.data, form.notes.data] # list to compare with current_subject_category_info
        # if the form data hasn't changed, just redirect to subject categories page
        if form_info == current_subject_category_info:
            return redirect(url_for('dash.dash_subject_categories'))
        # otherwise handle changes
        else:
            subject_category = SubjectCategory.query.filter(SubjectCategory.name.ilike(form.name.data)).first()
            # subject category doesn't already exist or is the current subject category, allow edit
            if subject_category is None or subject_category.name == current_subject_category.name:
                current_subject_category.name = form.name.data
                current_subject_category.notes = form.notes.data
                current_subject_category.updated_at = datetime.now(timezone.utc)
                current_subject_category.updated_by = current_user.id
                db.session.commit()
                return redirect(url_for('dash.dash_subject_categories'))
            # subject category already exists, prompt name change
            else:
                flash('Name must be unique!', 'form-error')
    return render_template(
        'dash/subject_categories/edit_subject_category.html',
        title='Dashboard - Edit Subject Category',
        form=form
    )

@bp.route('/dashboard/subject_categories/<id>/delete', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_subject_categories_delete(id):
    subject_category = SubjectCategory.query.filter(SubjectCategory.id == id).first()
    if subject_category != None:
        if len(subject_category.subjects) > 0:
            # Don't allow deletion of subject categories with subjects assigned
            return redirect(url_for('dash.dash_subject_categories'))
        form = deleteForm()
    else:
        return redirect(url_for('dash.dash_subject_categories'))

    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_subject_categories'))
    if form.validate_on_submit():
        # if the entered name doesn't match the subject_category name, prompt an error
        if form.name.data != subject_category.name:
            flash('Entered name does not match!', 'form-error')
        # subject_category name confirmed, delete subject_category
        else:
            db.session.delete(subject_category)
            db.session.commit()
            return redirect(url_for('dash.dash_subject_categories'))
    return render_template(
        'dash/subject_categories/delete_subject_category.html',
        title='Dashboard - Delete Subject Category',
        form=form,
        subject_category=subject_category
    )

# 
# 
# 
# 
# Status Labels
# 
# 
# 
#
@bp.route('/dashboard/statuslabels')
@login_required
@rank_required('SUPERADMIN', 'ADMIN', 'MODERATOR')
def dash_statuslabels():
    filters = get_session_filters('statuslabels')
    page = get_value(request.args.get('page', type=int), filters.get('page') if filters else None, 1)
    size = get_value(request.args.get('size', type=int), filters.get('size') if filters else None, 20)
    order = get_value(request.args.get('order', type=str), filters.get('order') if filters else None, 'asc')
    sort = get_value(request.args.get('sort', type=str), filters.get('sort') if filters else None, 'id')
    search = get_value(request.args.get('search', type=str), filters.get('search') if filters else None, '')
    set_session_filters('statuslabels', page, size, order, sort, search)
    columns = {
        'id': 'ID',
        'name': 'Name',
        'type': 'Status Type',
        'clips': 'Clips',
        'color': 'Color',
        'notes': 'Notes',
        'created_by': 'Created By',
        'created_at': 'Created At',
        'updated_by': 'Updated By',
        'updated_at': 'Updated At'
    }

    or_filters = [
        Status.name.ilike(f'%{search}%'),
        Status.type.ilike(f'%{search}%'),
        Status.color.ilike(f'%{search}%'),
        Status.notes.ilike(f'%{search}%')
    ]

    # Make sure the sort input is valid
    if sort in columns.keys():
        # Sorting by clip count requires joining Clip and Status tables
        if sort == 'clips':
            query = Status.query.outerjoin(Clip, Status.id == Clip.status_id).group_by(Status.id).filter(
                or_(*or_filters)
            ).order_by(func.count(Clip.id).desc() if order == 'desc' else func.count(Clip.id).asc())
        else:
            query = Status.query.filter(
                or_(*or_filters)
            ).order_by(getattr(Status, sort).desc() if order == 'desc' else getattr(Status, sort).asc())
    else:
        # Default to sort by id
        query = Status.query.filter(
            or_(*or_filters)
        ).order_by(Status.id.desc() if order == 'desc' else Status.id.asc())

    # compute clip counts in one query to avoid lazy reload for each status label
    clip_counts = dict(db.session.query(Clip.status_id, func.count(Clip.id)).group_by(Clip.status_id).all())
    # Default to page 1 if page number isn't valid
    if page > math.ceil(query.count()/size) or page < 1:
        page = 1
    status_labels = db.paginate(query, page=page, per_page=size, error_out=False)
    for status in status_labels.items:
        status.clip_count = clip_counts.get(status.id, 0)
    pages = status_labels.iter_pages(left_edge=2, left_current=1, right_edge=2, right_current=1)
    
    return render_template(
        'dash/statuslabels/statuslabels.html',
        title='Dashboard - Status Labels',
        status_labels=status_labels,
        page=page,
        pages=pages,
        size=size,
        order=order,
        sort=sort,
        search=search,
        columns=columns,
        permissions=get_permissions()
    )
    
@bp.route('/dashboard/statuslabels/create', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_statuslabels_create():
    form = statusLabelForm()
    
    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_statuslabels'))
    if form.validate_on_submit():
        status = Status.query.filter(Status.name.ilike(form.name.data)).first()
        # status doesn't already exist, create it
        if status is None:
            status = Status(name=form.name.data,
                            type=form.status_type.data,
                            color=form.color.data,
                            notes=form.notes.data,
                            created_at=datetime.now(timezone.utc),
                            updated_at=datetime.now(timezone.utc),
                            created_by=current_user.id,
                            updated_by=current_user.id)
            db.session.add(status)
            db.session.commit()
            return redirect(url_for('dash.dash_statuslabels'))
        # status already exists, prompt name change
        else:
            flash('Name must be unique!', 'form-error')
    return render_template(
        'dash/statuslabels/create_statuslabel.html',
        title='Dashboard - Create Status Label',
        form=form
    )
    
@bp.route('/dashboard/statuslabels/<id>', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN', 'MODERATOR')
def dash_statuslabels_view(id):
    filters = get_session_filters('clips')
    page = get_value(request.args.get('page', type=int), filters.get('page') if filters else None, 1)
    size = get_value(request.args.get('size', type=int), filters.get('size') if filters else None, 20)
    order = get_value(request.args.get('order', type=str), filters.get('order') if filters else None, 'desc')
    sort = get_value(request.args.get('sort', type=str), filters.get('sort') if filters else None, 'id')
    search = get_value(request.args.get('search', type=str), filters.get('search') if filters else None, '')
    set_session_filters('clips', page, size, order, sort, search)
    columns = {
        'id': 'ID',
        'broadcaster_name': 'Broadcaster',
        'creator_name': 'Creator',
        'title': 'Title',
        'title_override': 'Title Override',
        'view_count': 'Views',
        'created_at': 'Created At',
        'duration': 'Duration',
        'notes': 'Notes',
        'is_available_in_clip_player': 'In Clip Player',
        'category': 'Category',
        'status': 'Status',
        'themes': 'Themes',
        'subjects': 'Subjects',
        'layout': 'Layout',
        'updated_by': 'Updated By',
        'updated_at': 'Updated At',
        'twitch_id': 'Twitch ID',
    }

    or_filters = [
        Clip.twitch_id.ilike(f'%{search}%'),
        Clip.broadcaster_name.ilike(f'%{search}%'),
        Clip.creator_name.ilike(f'%{search}%'),
        Clip.title.ilike(f'%{search}%'),
        Clip.title_override.ilike(f'%{search}%'),
        Clip.notes.ilike(f'%{search}%')
    ]

    statuslabel = Status.query.filter(Status.id == id).first()
    # Make sure the sort input is valid
    if sort in columns.keys() and sort not in ['category', 'status', 'themes', 'subjects']:
        query = Clip.query.filter(
            or_(*or_filters),
            Clip.status_id == id
        ).order_by(getattr(Clip, sort).desc() if order == 'desc' else getattr(Clip, sort).asc())
    else:
        # Default to sort by id
        query = Clip.query.filter(
            or_(*or_filters),
            Clip.status_id == id
        ).order_by(Clip.id.desc() if order == 'desc' else Clip.id.asc())
    # Default to page 1 if page number isn't valid
    if page > math.ceil(query.count()/size) or page < 1:
        page = 1
    clips = db.paginate(query, page=page, per_page=size, error_out=False)
    pages = clips.iter_pages(left_edge=2, left_current=1, right_edge=2, right_current=1)
    
    return render_template(
        'dash/statuslabels/view_statuslabel.html',
        title=f'Dashboard - {statuslabel.name}',
        statuslabel=statuslabel,
        clips=clips,
        page=page,
        pages=pages,
        size=size,
        order=order,
        sort=sort,
        search=search,
        columns=columns,
        permissions=get_permissions()
    )

@bp.route('/dashboard/statuslabels/<id>/edit', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_statuslabels_edit(id):
    current_status = Status.query.filter(Status.id == id).first()
    current_status_info = []
    if current_status != None:
        current_status_info = [current_status.name, current_status.type, current_status.color, current_status.notes] # list to compare to for edits
        # populate the form with the existing data
        form = statusLabelForm(name=current_status.name,
                                status_type=current_status.type,
                                color=current_status.color,
                                notes=current_status.notes)
    else:
        return redirect(url_for('dash.dash_statuslabels'))

    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_statuslabels'))
    if form.validate_on_submit():
        form_info = [form.name.data, form.status_type.data, form.color.data, form.notes.data] # list to compare with current_status_info
        # if the form data hasn't changed, just redirect to statuslabels page
        if form_info == current_status_info:
            return redirect(url_for('dash.dash_statuslabels'))
        # otherwise handle changes
        else:
            status = Status.query.filter(Status.name.ilike(form.name.data)).first()
            # status doesn't already exist or is the current status, allow edit
            if status is None or status.name == current_status.name:
                current_status.name = form.name.data
                current_status.type = form.status_type.data
                current_status.color = form.color.data
                current_status.notes = form.notes.data
                current_status.updated_at = datetime.now(timezone.utc)
                current_status.updated_by = current_user.id
                db.session.commit()
                return redirect(url_for('dash.dash_statuslabels'))
            # status already exists, prompt name change
            else:
                flash('Name must be unique!', 'form-error')
    return render_template(
        'dash/statuslabels/edit_statuslabel.html',
        title='Dashboard - Edit Status Label',
        form=form
    )

@bp.route('/dashboard/statuslabels/<id>/delete', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_statuslabels_delete(id):
    status = Status.query.filter(Status.id == id).first()
    if status != None:
        if len(status.clips) > 0:
            # Don't allow deletion of statuses with clips assigned
            return redirect(url_for('dash.dash_statuslabels'))
        if status.id == 1:
            # Don't allow deletion of ID 1 since it is the default
            return redirect(url_for('dash.dash_statuslabels'))
        form = deleteForm()
    else:
        return redirect(url_for('dash.dash_statuslabels'))

    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_statuslabels'))
    if form.validate_on_submit():
        # if the entered name doesn't match the status name, prompt an error
        if form.name.data != status.name:
            flash('Entered name does not match!', 'form-error')
        # status name confirmed, delete status
        else:
            db.session.delete(status)
            db.session.commit()
            return redirect(url_for('dash.dash_statuslabels'))
    return render_template(
        'dash/statuslabels/delete_statuslabel.html',
        title='Dashboard - Delete Status Label',
        form=form,
        status=status
    )

# 
# 
# 
# 
# Layouts
# 
# 
# 
#
@bp.route('/dashboard/layouts')
@login_required
@rank_required('SUPERADMIN', 'ADMIN', 'MODERATOR')
def dash_layouts():
    filters = get_session_filters('layouts')
    page = get_value(request.args.get('page', type=int), filters.get('page') if filters else None, 1)
    size = get_value(request.args.get('size', type=int), filters.get('size') if filters else None, 20)
    order = get_value(request.args.get('order', type=str), filters.get('order') if filters else None, 'asc')
    sort = get_value(request.args.get('sort', type=str), filters.get('sort') if filters else None, 'id')
    search = get_value(request.args.get('search', type=str), filters.get('search') if filters else None, '')
    set_session_filters('layouts', page, size, order, sort, search)
    columns = {
        'id': 'ID',
        'name': 'Name',
        'clips': 'Clips',
        'notes': 'Notes',
        'created_by': 'Created By',
        'created_at': 'Created At',
        'updated_by': 'Updated By',
        'updated_at': 'Updated At'
    }

    or_filters = [
        Layout.name.ilike(f'%{search}%'),
        Layout.notes.ilike(f'%{search}%')
    ]

    # Make sure the sort input is valid
    if sort in columns.keys():
        # Sorting by clip count requires joining Clip and Layout tables
        if sort == 'clips':
            query = Layout.query.outerjoin(Clip, Layout.id == Clip.layout_id).group_by(Layout.id).filter(
                or_(*or_filters)
            ).order_by(db.func.count(Clip.id).desc() if order == 'desc' else db.func.count(Clip.id).asc())
        else:
            query = Layout.query.filter(
                or_(*or_filters)
            ).order_by(getattr(Layout, sort).desc() if order == 'desc' else getattr(Layout, sort).asc())
    else:
        # Default to sort by id
        query = Layout.query.filter(
            or_(*or_filters)
        ).order_by(Layout.id.desc() if order == 'desc' else Layout.id.asc())
    # Default to page 1 if page number isn't valid
    if page > math.ceil(query.count()/size) or page < 1:
        page = 1
    layouts = db.paginate(query, page=page, per_page=size, error_out=False)
    pages = layouts.iter_pages(left_edge=2, left_current=1, right_edge=2, right_current=1)
    
    return render_template(
        'dash/layouts/layouts.html',
        title='Dashboard - Layouts',
        layouts=layouts,
        page=page,
        pages=pages,
        size=size,
        order=order,
        sort=sort,
        search=search,
        columns=columns,
        permissions=get_permissions()
    )

@bp.route('/dashboard/layouts/<id>')
@login_required
@rank_required('SUPERADMIN', 'ADMIN', 'MODERATOR')
def dash_layouts_view(id):
    layout = Layout.query.filter(Layout.id == id).first()
    if layout == None:
        return redirect(url_for('dash.dash_layouts'))
    else:
        filters = get_session_filters('clips')
        page = get_value(request.args.get('page', type=int), filters.get('page') if filters else None, 1)
        size = get_value(request.args.get('size', type=int), filters.get('size') if filters else None, 20)
        order = get_value(request.args.get('order', type=str), filters.get('order') if filters else None, 'desc')
        sort = get_value(request.args.get('sort', type=str), filters.get('sort') if filters else None, 'id')
        search = get_value(request.args.get('search', type=str), filters.get('search') if filters else None, '')
        set_session_filters('clips', page, size, order, sort, search)
        columns = {
            'id': 'ID',
            'broadcaster_name': 'Broadcaster',
            'creator_name': 'Creator',
            'title': 'Title',
            'title_override': 'Title Override',
            'view_count': 'Views',
            'created_at': 'Created At',
            'duration': 'Duration',
            'notes': 'Notes',
            'is_available_in_clip_player': 'In Clip Player',
            'category': 'Category',
            'status': 'Status',
            'themes': 'Themes',
            'subjects': 'Subjects',
            'layout': 'Layout',
            'updated_by': 'Updated By',
            'updated_at': 'Updated At',
            'twitch_id': 'Twitch ID',
        }

        or_filters = [
            Clip.twitch_id.ilike(f'%{search}%'),
            Clip.broadcaster_name.ilike(f'%{search}%'),
            Clip.creator_name.ilike(f'%{search}%'),
            Clip.title.ilike(f'%{search}%'),
            Clip.title_override.ilike(f'%{search}%'),
            Clip.notes.ilike(f'%{search}%')
        ]

        # Make sure the sort input is valid
        if sort in columns.keys() and sort not in ['category', 'status', 'themes', 'subjects']:
            query = (
                Clip.query
                .join(Status, Clip.status_id == Status.id)
                .filter(
                    Status.type != 'Hidden',
                    Clip.layout_id == layout.id,
                    or_(*or_filters)
                )
                .order_by(getattr(Clip, sort).desc() if order == 'desc' else getattr(Clip, sort).asc())
            )
        else:
            # Default to sort by id
            query = (
                Clip.query
                .join(Status, Clip.status_id == Status.id)
                .filter(
                    Status.type != 'Hidden',
                    Clip.layout_id == layout.id,
                    or_(*or_filters)
                )
                .order_by(Clip.id.desc() if order == 'desc' else Clip.id.desc())
            )
        # Default to page 1 if page number isn't valid
        if page > math.ceil(query.count()/size) or page < 1:
            page = 1
        clips = db.paginate(query, page=page, per_page=size, error_out=False)
        pages = clips.iter_pages(left_edge=2, left_current=1, right_edge=2, right_current=1)
        return render_template(
            'dash/layouts/view_layout.html',
            title='Dashboard - View Layout',
            layout=layout,
            clips=clips,
            page=page,
            pages=pages,
            size=size,
            order=order,
            sort=sort,
            search=search,
            columns=columns,
            permissions=get_permissions()
        )

@bp.route('/dashboard/layouts/create', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_layouts_create():
    form = layoutForm()
    
    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_layouts'))
    if form.validate_on_submit():
        layout = Layout.query.filter(Layout.name.ilike(form.name.data)).first()
        # layout doesn't already exist, create it
        if layout is None:
            layout = Layout(name=form.name.data,
                                notes=form.notes.data,
                                created_at=datetime.now(timezone.utc),
                                updated_at=datetime.now(timezone.utc),
                                created_by=current_user.id,
                                updated_by=current_user.id)
            db.session.add(layout)
            db.session.commit()
            return redirect(url_for('dash.dash_layouts'))
        # layout already exists, prompt name change
        else:
            flash('Name must be unique!', 'form-error')
    return render_template(
        'dash/layouts/create_layout.html',
        title='Dashboard - Create Layout',
        form=form
    )

@bp.route('/dashboard/layouts/<id>/edit', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_layouts_edit(id):
    current_layout = Layout.query.filter(Layout.id == id).first()
    current_layout_info = []
    if current_layout != None:
        current_layout_info = [current_layout.name, current_layout.notes] # list to compare to for edits
        # populate the form with the existing data
        form = layoutForm(name=current_layout.name, notes=current_layout.notes)
    else:
        return redirect(url_for('dash.dash_layouts'))

    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_layouts'))
    if form.validate_on_submit():
        form_info = [form.name.data, form.notes.data] # list to compare with current_layout_info
        # if the form data hasn't changed, just redirect to layouts page
        if form_info == current_layout_info:
            return redirect(url_for('dash.dash_layouts'))
        # otherwise handle changes
        else:
            layout = Layout.query.filter(Layout.name.ilike(form.name.data)).first()
            # layout doesn't already exist or is the current layout, allow edit
            if layout is None or layout.name == current_layout.name:
                current_layout.name = form.name.data
                current_layout.notes = form.notes.data
                current_layout.updated_by = current_user.id
                current_layout.updated_at = datetime.now(timezone.utc)
                db.session.commit()
                return redirect(url_for('dash.dash_layouts'))
            # layout already exists, prompt name change
            else:
                flash('Name must be unique!', 'form-error')
    return render_template(
        'dash/layouts/edit_layout.html',
        title='Dashboard - Edit Layout',
        form=form
    )

@bp.route('/dashboard/layouts/<id>/delete', methods=['GET', 'POST'])
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_layouts_delete(id):
    layout = Layout.query.filter(Layout.id == id).first()
    if layout != None:
        if len(layout.clips) > 0:
            # Don't allow deletion of layouts with clips assigned
            return redirect(url_for('dash.dash_layouts'))
        form = deleteForm()
    else:
        return redirect(url_for('dash.dash_layouts'))

    if request.method == 'POST':
        if form.cancel.data:
            return redirect(url_for('dash.dash_layouts'))
    if form.validate_on_submit():
        # if the entered name doesn't match the layout name, prompt an error
        if form.name.data != layout.name:
            flash('Entered name does not match!', 'form-error')
        # layout name confirmed, delete layout
        else:
            db.session.delete(layout)
            db.session.commit()
            return redirect(url_for('dash.dash_layouts'))
    return render_template(
        'dash/layouts/delete_layout.html',
        title='Dashboard - Delete Layout',
        form=form,
        layout=layout
    )

# 
#
#
#
# Reports
#
#
#
#
@bp.route('/dashboard/reports/activity')
@login_required
@rank_required('SUPERADMIN', 'ADMIN')
def dash_reports_activity():
    filters = get_session_filters('activity')
    page = get_value(request.args.get('page', type=int), filters.get('page') if filters else None, 1)
    size = get_value(request.args.get('size', type=int), filters.get('size') if filters else None, 20)
    order = get_value(request.args.get('order', type=str), filters.get('order') if filters else None, 'desc')
    sort = get_value(request.args.get('sort', type=str), filters.get('sort') if filters else None, 'id')
    search = get_value(request.args.get('search', type=str), filters.get('search') if filters else None, '')
    set_session_filters('activity', page, size, order, sort, search)
    columns = {
        'id': 'ID',
        'timestamp': 'Timestamp',
        'admin': 'Created By',
        'action': 'Action',
        'table_name': 'Table Name',
        'row_id': 'Row ID',
        'row_twitch_id': 'Row Twitch ID',
        'changes_json': 'Changed'
    }

    or_filters = [
        ActivityLog.id.ilike(f'%{search}%'),
        ActivityLog.table_name.ilike(f'%{search}%'),
        ActivityLog.row_id.ilike(f'%{search}%'),
        ActivityLog.row_twitch_id.ilike(f'%{search}%'),
        ActivityLog.timestamp.ilike(f'%{search}%'),
        ActivityLog.action.ilike(f'%{search}%'),
        ActivityLog.changes.ilike(f'%{search}%')
    ]

    # Make sure the sort input is valid
    if sort in columns.keys() and sort != 'changes_json':
        query = ActivityLog.query.filter(
            or_(*or_filters)
        ).order_by(getattr(ActivityLog, sort).desc() if order == 'desc' else getattr(ActivityLog, sort).asc())
    else:
        # Default to sort by id
        query = ActivityLog.query.filter(
            or_(*or_filters)
        ).order_by(ActivityLog.id.asc() if order == 'asc' else ActivityLog.id.desc())
    # Default to page 1 if page number isn't valid
    if page > math.ceil(query.count()/size) or page < 1:
        page = 1
    activities = db.paginate(query, page=page, per_page=size, error_out=False)
    
    for activity in activities.items:
        activity.changes_json = None
        if activity.changes:
            activity.changes_json = json.loads(activity.changes)

    pages = activities.iter_pages(left_edge=2, left_current=1, right_edge=2, right_current=1)
    
    return render_template(
        'dash/reports/activity.html', 
        title='Dashboard - Activity Report',
        activities=activities,
        page=page,
        pages=pages,
        size=size,
        order=order,
        sort=sort,
        search=search,
        columns=columns
    )

@bp.route('/dashboard/reports/goaccess', methods=['GET'])
@login_required
@rank_required('SUPERADMIN')
def dash_reports_goaccess():
    
    return render_template(
        'dash/reports/goaccess.html',
        title='Dashboard - GoAccess Reports',
        now=int(datetime.now(timezone.utc).timestamp())
    )

@bp.route('/dashboard/reports/database', methods=['GET'])
@login_required
@rank_required('SUPERADMIN')
def dash_reports_database():
    
    tables_result = db.session.execute(text("""
        SELECT table_name, table_rows, round((data_length + index_length) / 1024 / 1024, 2) AS 'Size (MB)'
        FROM information_schema.tables
        WHERE table_schema = 'cliprepo'
        ORDER BY (data_length + index_length)
        DESC
    """))
    tables_rows = tables_result.fetchall()

    bytes_result = db.session.execute(text("""
        SHOW GLOBAL STATUS LIKE 'Bytes_%'
    """))
    bytes_rows = bytes_result.fetchall()

    status_com_result = db.session.execute(text("""
        SHOW GLOBAL STATUS LIKE 'Com_%'
    """))
    status_com_rows = status_com_result.fetchall()

    connection_result = db.session.execute(text("""
        SHOW GLOBAL STATUS LIKE 'Connection%'
    """))
    connection_rows = connection_result.fetchall()

    innodb_result = db.session.execute(text("""
        SHOW GLOBAL STATUS LIKE 'Innodb_%'
    """))
    innodb_rows = innodb_result.fetchall()

    queries_result = db.session.execute(text("""
        SHOW GLOBAL STATUS LIKE 'Queries'
    """))
    queries_rows = queries_result.fetchall()

    select_result = db.session.execute(text("""
        SHOW GLOBAL STATUS LIKE 'Select%'
    """))
    select_rows = select_result.fetchall()

    threads_result = db.session.execute(text("""
        SHOW GLOBAL STATUS LIKE 'Threads_%'
    """))
    threads_rows = threads_result.fetchall()

    uptime_result = db.session.execute(text("""
        SHOW GLOBAL STATUS LIKE 'Uptime%'
    """))
    uptime_rows = uptime_result.fetchall()

    return render_template(
        'dash/reports/database.html',
        title='Dashboard - Database Reports',
        tables_rows=tables_rows,
        bytes_rows=bytes_rows,
        status_com_rows=status_com_rows,
        connection_rows=connection_rows,
        innodb_rows=innodb_rows,
        queries_rows=queries_rows,
        select_rows=select_rows,
        threads_rows=threads_rows,
        uptime_rows=uptime_rows
    )