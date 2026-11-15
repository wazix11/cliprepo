from datetime import datetime, timezone
import sqlalchemy as sa
import sqlalchemy.orm as so
from flask_login import UserMixin
from flask import url_for
from typing import List
from app import db, login
from app.permissions import ModelPermissions, has_min_rank

# Define the association table between User and Clip for upvotes
upvotes = sa.Table(
    'upvotes',
    db.metadata,
    sa.Column('user_id', sa.Integer, sa.ForeignKey('user.id'), primary_key=True),
    sa.Column('clip_id', sa.Integer, sa.ForeignKey('clip.id'), primary_key=True)
)

# Define the association table between Clip and Theme
clip_themes = sa.Table(
    'clip_themes',
    db.metadata,
    sa.Column('clip_id', sa.Integer, sa.ForeignKey('clip.id'), primary_key=True),
    sa.Column('theme_id', sa.Integer, sa.ForeignKey('theme.id'), primary_key=True)
)

# Define the association table between Clip and Subject
clip_subjects = sa.Table(
    'clip_subjects',
    db.metadata,
    sa.Column('clip_id', sa.Integer, sa.ForeignKey('clip.id'), primary_key=True),
    sa.Column('subject_id', sa.Integer, sa.ForeignKey('subject.id'), primary_key=True)
)

class Rank(UserMixin, db.Model):
    id: so.Mapped[int] = so.mapped_column(sa.Integer, primary_key=True)
    name: so.Mapped[str] = so.mapped_column(sa.String(16), index=True, nullable=False, unique=True)

    users: so.Mapped[List['User']] = so.relationship(back_populates='rank')

    def __repr__(self):
        return f"<Rank id={self.id} name='{self.name}'>"

class User(UserMixin, db.Model):
    id: so.Mapped[int] = so.mapped_column(sa.Integer, primary_key=True)
    twitch_id: so.Mapped[int] = so.mapped_column(sa.Integer, index=True, unique=True)
    login: so.Mapped[str] = so.mapped_column(sa.String(32), nullable=True)
    display_name: so.Mapped[str] = so.mapped_column(sa.String(32), index=True, unique=True)
    profile_image_url: so.Mapped[str] = so.mapped_column(sa.String(256), nullable=True)
    contributions: so.Mapped[int] = so.mapped_column(sa.Integer, default=0, nullable=False)
    last_verified: so.Mapped[datetime] = so.mapped_column(sa.DateTime, nullable=True)
    expires_at: so.Mapped[datetime] = so.mapped_column(sa.DateTime, nullable=True)
    token_scope: so.Mapped[str] = so.mapped_column(sa.String(256), nullable=True)
    access_token: so.Mapped[str] = so.mapped_column(sa.String(64), nullable=True)
    refresh_token: so.Mapped[str] = so.mapped_column(sa.String(64), nullable=True)
    notes: so.Mapped[str] = so.mapped_column(sa.Text, nullable=True)
    login_enabled: so.Mapped[bool] = so.mapped_column(sa.Boolean, server_default=sa.true(), nullable=False)
    updated_at: so.Mapped[datetime] = so.mapped_column(sa.DateTime,
                                                       default=lambda: datetime.now(timezone.utc),
                                                       onupdate=lambda: datetime.now(timezone.utc),
                                                       nullable=True)

    rank_id: so.Mapped[int] = so.mapped_column(sa.ForeignKey(Rank.id), index=True, default=1)
    rank: so.Mapped[Rank] = so.relationship(back_populates='users')

    # Relationship to track clips a user has upvoted
    upvoted_clips: so.Mapped[List['Clip']] = so.relationship('Clip', secondary=upvotes, back_populates='upvoted_by')

    # Relationship to track activities performed by the user (admin)
    activities: so.Mapped[List['ActivityLog']] = so.relationship(back_populates='admin')

    updated_by: so.Mapped[int] = so.mapped_column(sa.Integer, sa.ForeignKey('user.id'), nullable=True)
    # Relationship to track the user who updated this user and users updated by this user
    updated_by_user: so.Mapped['User'] = so.relationship(
        'User',
        remote_side='User.id',
        back_populates='updated_users'
    )
    updated_users: so.Mapped[List['User']] = so.relationship(
        'User',
        back_populates='updated_by_user'
    )

    # Relationship to track API keys created by the user
    api_keys: so.Mapped[List['ApiKey']] = so.relationship('ApiKey', back_populates='created_by_user')

    # Relationships to track categories created/updated by the user
    categories: so.Mapped[List['Category']] = so.relationship(
        'Category', back_populates='created_by_user', foreign_keys='Category.created_by'
    )
    updated_categories: so.Mapped[List['Category']] = so.relationship(
        'Category', back_populates='updated_by_user', foreign_keys='Category.updated_by'
    )

    # Relationships to track themes created/updated by the user
    themes: so.Mapped[List['Theme']] = so.relationship(
        'Theme', back_populates='created_by_user', foreign_keys='Theme.created_by'
    )
    updated_themes: so.Mapped[List['Theme']] = so.relationship(
        'Theme', back_populates='updated_by_user', foreign_keys='Theme.updated_by'
    )

    # Relationships to track statuses created/updated by the user
    statuses: so.Mapped[List['Status']] = so.relationship(
        'Status', back_populates='created_by_user', foreign_keys='Status.created_by'
    )
    updated_statuses: so.Mapped[List['Status']] = so.relationship(
        'Status', back_populates='updated_by_user', foreign_keys='Status.updated_by'
    )

    # Relationships to track subjects created/updated by the user
    subjects: so.Mapped[List['Subject']] = so.relationship(
        'Subject', back_populates='created_by_user', foreign_keys='Subject.created_by'
    )
    updated_subjects: so.Mapped[List['Subject']] = so.relationship(
        'Subject', back_populates='updated_by_user', foreign_keys='Subject.updated_by'
    )

    # Relationships to track subject categories created/updated by the user
    subject_categories: so.Mapped[List['Subject']] = so.relationship(
        'SubjectCategory', back_populates='created_by_user', foreign_keys='SubjectCategory.created_by'
    )
    updated_subject_categories: so.Mapped[List['Subject']] = so.relationship(
        'SubjectCategory', back_populates='updated_by_user', foreign_keys='SubjectCategory.updated_by'
    )

    # Relationships to track layouts created/updated by the user
    layouts: so.Mapped[List['Layout']] = so.relationship(
        'Layout', back_populates='created_by_user', foreign_keys='Layout.created_by'
    )
    updated_layouts: so.Mapped[List['Layout']] = so.relationship(
        'Layout', back_populates='updated_by_user', foreign_keys='Layout.updated_by'
    )
    
    updated_clips: so.Mapped[List['Clip']] = so.relationship(
        'Clip',
        back_populates='updated_by_user',
        foreign_keys='Clip.updated_by'
    )

    def view_url(self):
        return url_for('dash.dash_users_view', id=self.id)
    
    def edit_url(self):
        return url_for('dash.dash_users_edit', id=self.id)

    def delete_url(self):
        return url_for('dash.dash_users_delete', id=self.id)
    
    def is_deletable(self, user=None):
        if hasattr(user, 'rank_id'):
            if user.rank_id >= 4 and user.rank_id > self.rank_id:
                return True
        return False

    @classmethod
    def permissions_for(cls, user):
        can_view = has_min_rank(user, 3)
        can_edit = has_min_rank(user, 4)
        return ModelPermissions(
            can_view=can_view,
            can_edit=can_edit
        )

    def __repr__(self):
        return f"<User id='{self.id}' login='{self.login}' display_name='{self.display_name}' rank='{self.rank}' contributions={self.contributions}>"

class ApiKey(db.Model):
    id: so.Mapped[int] = so.mapped_column(sa.Integer, primary_key=True)
    key_id: so.Mapped[str] = so.mapped_column(sa.String(64), unique=True, nullable=False)
    key_hash: so.Mapped[str] = so.mapped_column(sa.String(256), unique=True, nullable=False)
    name: so.Mapped[str] = so.mapped_column(sa.String(64), unique=True, nullable=False)
    created_at: so.Mapped[datetime] = so.mapped_column(sa.DateTime, default=lambda: datetime.now(timezone.utc), nullable=True)
    used_at: so.Mapped[datetime] = so.mapped_column(sa.DateTime, default=lambda: datetime.now(timezone.utc), nullable=True)
    uses: so.Mapped[int] = so.mapped_column(sa.Integer, default=0, nullable=False)

    # Relationship to track which user created the API key
    created_by: so.Mapped[int] = so.mapped_column(sa.Integer, sa.ForeignKey('user.id'), nullable=True)
    created_by_user: so.Mapped['User'] = so.relationship('User', back_populates='api_keys', foreign_keys=[created_by])

    def delete_url(self):
        return url_for('api.api_delete', id=self.id)
    
    def is_deletable(self, user=None):
        if hasattr(user, 'rank_id'):
            if user.rank_id >= 3:
                return True
        return False

    def __repr__(self):
        return f'<ApiKey {self.name}>'

@login.user_loader
def load_user(id):
    return db.session.get(User, int(id))

class Category(db.Model):
    id: so.Mapped[int] = so.mapped_column(sa.Integer, primary_key=True)
    name: so.Mapped[str] = so.mapped_column(sa.String(32), unique=True, nullable=False)
    notes: so.Mapped[str] = so.mapped_column(sa.Text, nullable=True)
    created_at: so.Mapped[datetime] = so.mapped_column(sa.DateTime, default=lambda: datetime.now(timezone.utc), nullable=True)
    updated_at: so.Mapped[datetime] = so.mapped_column(sa.DateTime,
                                                       default=lambda: datetime.now(timezone.utc),
                                                       onupdate=lambda: datetime.now(timezone.utc),
                                                       nullable=True)

    # Relationship to track which user created a category
    created_by: so.Mapped[int] = so.mapped_column(sa.Integer, sa.ForeignKey('user.id'), nullable=True)
    created_by_user: so.Mapped['User'] = so.relationship('User', back_populates='categories', foreign_keys=[created_by])

    # Relationship to track which user last updated a category
    updated_by: so.Mapped[int] = so.mapped_column(sa.Integer, sa.ForeignKey('user.id'), nullable=True)
    updated_by_user: so.Mapped['User'] = so.relationship('User', back_populates='updated_categories', foreign_keys=[updated_by])

    clips: so.Mapped[List['Clip']] = so.relationship(back_populates='category')

    def view_url(self):
        return url_for('dash.dash_categories_view', id=self.id)
    
    def edit_url(self):
        return url_for('dash.dash_categories_edit', id=self.id)

    def delete_url(self):
        return url_for('dash.dash_categories_delete', id=self.id)
    
    def is_deletable(self, user=None):
        if hasattr(user, 'rank_id'):
            if user.rank_id >= 3:
                return not self.clips
        return False

    @classmethod
    def permissions_for(cls, user):
        can_create = has_min_rank(user, 3)
        can_view = has_min_rank(user, 2)
        can_edit = has_min_rank(user, 3)
        return ModelPermissions(
            can_create=can_create,
            create_url=url_for('dash.dash_categories_create'),
            can_view=can_view,
            can_edit=can_edit,
        )
    
    def __repr__(self):
        return f'<Category {self.name}>'
    
class Theme(db.Model):
    id: so.Mapped[int] = so.mapped_column(sa.Integer, primary_key=True)
    name: so.Mapped[str] = so.mapped_column(sa.String(32), unique=True, nullable=False)
    notes: so.Mapped[str] = so.mapped_column(sa.Text, nullable=True)
    created_at: so.Mapped[datetime] = so.mapped_column(sa.DateTime, default=lambda: datetime.now(timezone.utc), nullable=True)
    updated_at: so.Mapped[datetime] = so.mapped_column(sa.DateTime,
                                                       default=lambda: datetime.now(timezone.utc),
                                                       onupdate=lambda: datetime.now(timezone.utc),
                                                       nullable=True)

    # Relationship to track which user created a theme
    created_by: so.Mapped[int] = so.mapped_column(sa.Integer, sa.ForeignKey('user.id'), nullable=True)
    created_by_user: so.Mapped['User'] = so.relationship('User', back_populates='themes', foreign_keys=[created_by])

    # Relationship to track which user last updated a theme
    updated_by: so.Mapped[int] = so.mapped_column(sa.Integer, sa.ForeignKey('user.id'), nullable=True)
    updated_by_user: so.Mapped['User'] = so.relationship('User', back_populates='updated_themes', foreign_keys=[updated_by])

    # Relationship to track clips associated with a theme
    clips: so.Mapped[List['Clip']] = so.relationship('Clip', secondary=clip_themes, back_populates='themes')

    def view_url(self):
        return url_for('dash.dash_themes_view', id=self.id)
    
    def edit_url(self):
        return url_for('dash.dash_themes_edit', id=self.id)

    def delete_url(self):
        return url_for('dash.dash_themes_delete', id=self.id)
    
    def is_deletable(self, user=None):
        if hasattr(user, 'rank_id'):
            if user.rank_id >= 3:
                return not self.clips
        return False

    @classmethod
    def permissions_for(cls, user):
        can_create = has_min_rank(user, 3)
        can_view = has_min_rank(user, 2)
        can_edit = has_min_rank(user, 3)
        return ModelPermissions(
            can_create=can_create,
            create_url=url_for('dash.dash_themes_create'),
            can_view=can_view,
            can_edit=can_edit,
        )

    def __repr__(self):
        return f'<Theme {self.name}>'
    
class Status(db.Model):
    id: so.Mapped[int] = so.mapped_column(sa.Integer, primary_key=True)
    name: so.Mapped[str] = so.mapped_column(sa.String(32), unique=True, nullable=False)
    type = sa.Column(sa.Enum('Visible', 'Pending', 'Hidden', name='status_types'), nullable=False)
    color: so.Mapped[str] = so.mapped_column(sa.String(7), nullable=False)
    notes: so.Mapped[str] = so.mapped_column(sa.Text, nullable=True)
    created_at: so.Mapped[datetime] = so.mapped_column(sa.DateTime, default=lambda: datetime.now(timezone.utc), nullable=True)
    updated_at: so.Mapped[datetime] = so.mapped_column(sa.DateTime,
                                                       default=lambda: datetime.now(timezone.utc),
                                                       onupdate=lambda: datetime.now(timezone.utc),
                                                       nullable=True)

    # Relationship to track which user created a status
    created_by: so.Mapped[int] = so.mapped_column(sa.Integer, sa.ForeignKey('user.id'), nullable=True)
    created_by_user: so.Mapped['User'] = so.relationship('User', back_populates='statuses', foreign_keys=[created_by])

    # Relationship to track which user last updated a status
    updated_by: so.Mapped[int] = so.mapped_column(sa.Integer, sa.ForeignKey('user.id'), nullable=True)
    updated_by_user: so.Mapped['User'] = so.relationship('User', back_populates='updated_statuses', foreign_keys=[updated_by])

    # Relationship to track clips associated with a status
    clips: so.Mapped[List['Clip']] = so.relationship(back_populates='status')

    def view_url(self):
        return url_for('dash.dash_statuslabels_view', id=self.id)
    
    def edit_url(self):
        return url_for('dash.dash_statuslabels_edit', id=self.id)

    def delete_url(self):
        return url_for('dash.dash_statuslabels_delete', id=self.id)
    
    def is_deletable(self, user=None, clip_count=0):
        if hasattr(user, 'rank_id'):
            if user.rank_id >= 3:
                return clip_count == 0
        return False

    @classmethod
    def permissions_for(cls, user):
        can_create = has_min_rank(user, 3)
        can_view = has_min_rank(user, 2)
        can_edit = has_min_rank(user, 3)
        return ModelPermissions(
            can_create=can_create,
            create_url=url_for('dash.dash_statuslabels_create'),
            can_view=can_view,
            can_edit=can_edit,
        )

    def __repr__(self):
        return f'<Status {self.name}>'

class SubjectCategory(db.Model):
    id: so.Mapped[int] = so.mapped_column(sa.Integer, primary_key=True)
    name: so.Mapped[str] = so.mapped_column(sa.String(32), unique=True, nullable=False)
    notes: so.Mapped[str] = so.mapped_column(sa.Text, nullable=True)
    created_at: so.Mapped[datetime] = so.mapped_column(sa.DateTime, default=lambda: datetime.now(timezone.utc), nullable=True)
    updated_at: so.Mapped[datetime] = so.mapped_column(sa.DateTime,
                                                       default=lambda: datetime.now(timezone.utc),
                                                       onupdate=lambda: datetime.now(timezone.utc),
                                                       nullable=True)

    # Relationship to track which user created a subject category
    created_by: so.Mapped[int] = so.mapped_column(sa.Integer, sa.ForeignKey('user.id'), nullable=True)
    created_by_user: so.Mapped['User'] = so.relationship('User', back_populates='subject_categories', foreign_keys=[created_by])

    # Relationship to track which user last updated a subject category
    updated_by: so.Mapped[int] = so.mapped_column(sa.Integer, sa.ForeignKey('user.id'), nullable=True)
    updated_by_user: so.Mapped['User'] = so.relationship('User', back_populates='updated_subject_categories', foreign_keys=[updated_by])

    # Relationship to track subjects associated with a subject category
    subjects: so.Mapped[List['Subject']] = so.relationship(back_populates='category')

    def view_url(self):
        return url_for('dash.dash_subject_categories_view', id=self.id)
    
    def edit_url(self):
        return url_for('dash.dash_subject_categories_edit', id=self.id)

    def delete_url(self):
        return url_for('dash.dash_subject_categories_delete', id=self.id)
    
    def is_deletable(self, user=None):
        if hasattr(user, 'rank_id'):
            if user.rank_id >= 3:
                return not self.subjects
        return False

    @classmethod
    def permissions_for(cls, user):
        can_create = has_min_rank(user, 3)
        can_view = has_min_rank(user, 2)
        can_edit = has_min_rank(user, 3)
        return ModelPermissions(
            can_create=can_create,
            create_url=url_for('dash.dash_subject_categories_create'),
            can_view=can_view,
            can_edit=can_edit,
        )

    def __repr__(self):
        return f'<Subject Category {self.name}>'

class Subject(db.Model):
    id: so.Mapped[int] = so.mapped_column(sa.Integer, primary_key=True)
    name: so.Mapped[str] = so.mapped_column(sa.String(32), unique=True, nullable=False)
    subtext: so.Mapped[str] = so.mapped_column(sa.String(32), nullable=True)
    keywords: so.Mapped[str] = so.mapped_column(sa.String(64), nullable=True)
    notes: so.Mapped[str] = so.mapped_column(sa.Text, nullable=True)
    created_at: so.Mapped[datetime] = so.mapped_column(sa.DateTime, default=lambda: datetime.now(timezone.utc), nullable=True)
    updated_at: so.Mapped[datetime] = so.mapped_column(sa.DateTime,
                                                       default=lambda: datetime.now(timezone.utc),
                                                       onupdate=lambda: datetime.now(timezone.utc),
                                                       nullable=True)
    public: so.Mapped[bool] = so.mapped_column(sa.Boolean, nullable=False)

    # Relationship to track which user created a subject
    created_by: so.Mapped[int] = so.mapped_column(sa.Integer, sa.ForeignKey('user.id'), nullable=True)
    created_by_user: so.Mapped['User'] = so.relationship('User', back_populates='subjects', foreign_keys=[created_by])

    # Relationship to track which user last updated a subject
    updated_by: so.Mapped[int] = so.mapped_column(sa.Integer, sa.ForeignKey('user.id'), nullable=True)
    updated_by_user: so.Mapped['User'] = so.relationship('User', back_populates='updated_subjects', foreign_keys=[updated_by])

    # Relationship to track subject categories associated with a subject
    category_id: so.Mapped[int] = so.mapped_column(sa.ForeignKey(SubjectCategory.id), index=True, nullable=True)
    category: so.Mapped['SubjectCategory'] = so.relationship(back_populates='subjects')

    # Relationship to track clips associated with a subject
    clips: so.Mapped[List['Clip']] = so.relationship('Clip', secondary=clip_subjects, back_populates='subjects')

    def view_url(self):
        return url_for('dash.dash_subjects_view', id=self.id)
    
    def edit_url(self):
        return url_for('dash.dash_subjects_edit', id=self.id)

    def delete_url(self):
        return url_for('dash.dash_subjects_delete', id=self.id)
    
    def is_deletable(self, user=None):
        if hasattr(user, 'rank_id'):
            if user.rank_id >= 3:
                return not self.clips
        return False

    @classmethod
    def permissions_for(cls, user):
        can_create = has_min_rank(user, 3)
        can_view = has_min_rank(user, 2)
        can_edit = has_min_rank(user, 3)
        return ModelPermissions(
            can_create=can_create,
            create_url=url_for('dash.dash_subjects_create'),
            can_view=can_view,
            can_edit=can_edit,
        )

    def __repr__(self):
        return f'<Subject {self.name}>'
    
class Layout(db.Model):
    id: so.Mapped[int] = so.mapped_column(sa.Integer, primary_key=True)
    name: so.Mapped[str] = so.mapped_column(sa.String(32), unique=True, nullable=False)
    notes: so.Mapped[str] = so.mapped_column(sa.Text, nullable=True)
    created_at: so.Mapped[datetime] = so.mapped_column(sa.DateTime, default=lambda: datetime.now(timezone.utc), nullable=True)
    updated_at: so.Mapped[datetime] = so.mapped_column(sa.DateTime,
                                                       default=lambda: datetime.now(timezone.utc),
                                                       onupdate=lambda: datetime.now(timezone.utc),
                                                       nullable=True)

    # Relationship to track which user created a layout
    created_by: so.Mapped[int] = so.mapped_column(sa.Integer, sa.ForeignKey('user.id'), nullable=True)
    created_by_user: so.Mapped['User'] = so.relationship('User', back_populates='layouts', foreign_keys=[created_by])

    # Relationship to track which user last updated a layout
    updated_by: so.Mapped[int] = so.mapped_column(sa.Integer, sa.ForeignKey('user.id'), nullable=True)
    updated_by_user: so.Mapped['User'] = so.relationship('User', back_populates='updated_layouts', foreign_keys=[updated_by])

    clips: so.Mapped[List['Clip']] = so.relationship(back_populates='layout')

    def view_url(self):
        return url_for('dash.dash_layouts_view', id=self.id)
    
    def edit_url(self):
        return url_for('dash.dash_layouts_edit', id=self.id)

    def delete_url(self):
        return url_for('dash.dash_layouts_delete', id=self.id)
    
    def is_deletable(self, user=None):
        if hasattr(user, 'rank_id'):
            if user.rank_id >= 3:
                return not self.clips
        return False

    @classmethod
    def permissions_for(cls, user):
        can_create = has_min_rank(user, 3)
        can_view = has_min_rank(user, 2)
        can_edit = has_min_rank(user, 3)
        return ModelPermissions(
            can_create=can_create,
            create_url=url_for('dash.dash_layouts_create'),
            can_view=can_view,
            can_edit=can_edit,
        )
    
    def __repr__(self):
        return f'<Layout {self.name}>'
    
class Clip(db.Model):
    id: so.Mapped[int] = so.mapped_column(sa.Integer, primary_key=True)
    twitch_id: so.Mapped[str] = so.mapped_column(sa.String(128), unique=True)
    url: so.Mapped[str] = so.mapped_column(sa.String(128))
    embed_url: so.Mapped[str] = so.mapped_column(sa.String(128))
    broadcaster_id: so.Mapped[int] = so.mapped_column(sa.Integer)
    broadcaster_name: so.Mapped[str] = so.mapped_column(sa.String(32), index=True)
    creator_id: so.Mapped[int] = so.mapped_column(sa.Integer)
    creator_name: so.Mapped[str] = so.mapped_column(sa.String(32), index=True)
    video_id: so.Mapped[str] = so.mapped_column(sa.String(32), nullable=True)
    game_id: so.Mapped[str] = so.mapped_column(sa.String(32), nullable=True)
    language: so.Mapped[str] = so.mapped_column(sa.String(16), nullable=True)
    title: so.Mapped[str] = so.mapped_column(sa.String(256))
    title_override: so.Mapped[str] = so.mapped_column(sa.String(256), nullable=True)
    view_count: so.Mapped[int] = so.mapped_column(sa.Integer)
    created_at: so.Mapped[str] = so.mapped_column(sa.String(32))
    thumbnail_url: so.Mapped[str] = so.mapped_column(sa.String(256))
    duration: so.Mapped[float] = so.mapped_column(sa.Float)
    vod_offset: so.Mapped[int] = so.mapped_column(sa.Integer, nullable=True)
    is_featured: so.Mapped[bool] = so.mapped_column(sa.Boolean)
    notes: so.Mapped[str] = so.mapped_column(sa.Text, nullable=True)
    is_available_in_clip_player: so.Mapped[bool] = so.mapped_column(sa.Boolean, nullable=True)
    updated_at: so.Mapped[datetime] = so.mapped_column(sa.DateTime,
                                                       default=lambda: datetime.now(timezone.utc),
                                                       onupdate=lambda: datetime.now(timezone.utc),
                                                       nullable=True)

    category_id: so.Mapped[int] = so.mapped_column(sa.ForeignKey(Category.id), index=True, nullable=True)
    category: so.Mapped['Category'] = so.relationship(back_populates='clips')

    status_id: so.Mapped[int] = so.mapped_column(sa.ForeignKey(Status.id), index=True, nullable=True)
    status: so.Mapped['Status'] = so.relationship(back_populates='clips')

    layout_id: so.Mapped[int] = so.mapped_column(sa.ForeignKey(Layout.id), index=True, nullable=True)
    layout: so.Mapped['Layout'] = so.relationship(back_populates='clips')

    # Relationship to track which user last updated a clip
    updated_by: so.Mapped[int] = so.mapped_column(sa.Integer, sa.ForeignKey('user.id'), nullable=True)
    updated_by_user: so.Mapped['User'] = so.relationship('User', back_populates='updated_clips', foreign_keys=[updated_by])

    # Relationship to track users who upvoted this clip
    upvoted_by: so.Mapped[List['User']] = so.relationship('User', secondary=upvotes, back_populates='upvoted_clips')

    # Relationship to track themes associated with a clip
    themes: so.Mapped[List['Theme']] = so.relationship('Theme', secondary=clip_themes, back_populates='clips')

    # Relationship to track subjects associated with a clip
    subjects: so.Mapped[List['Subject']] = so.relationship('Subject', secondary=clip_subjects, back_populates='clips')

    def view_url(self):
        return url_for('dash.dash_clips_view', id=self.id)
    
    def edit_url(self):
        return url_for('dash.dash_clips_edit', id=self.id)

    def delete_url(self):
        return url_for('dash.dash_clips_delete', id=self.id)
    
    def is_deletable(self, user=None):
        if hasattr(user, 'rank_id'):
            if user.rank_id >= 4:
                return True
        return False

    @classmethod
    def permissions_for(cls, user):
        can_view = has_min_rank(user, 2)
        can_edit = has_min_rank(user, 2)
        return ModelPermissions(
            can_view=can_view,
            can_edit=can_edit,
        )

    def __repr__(self):
        return f"<Clip id='{self.id}' title='{self.title}' creator_name='{self.creator_name}'>"
    
class Statistics(db.Model):
    id: so.Mapped[int] = so.mapped_column(sa.Integer, primary_key=True)
    date: so.Mapped[datetime] = so.mapped_column(sa.Date, nullable=False)
    total_clips: so.Mapped[int] = so.mapped_column(sa.Integer, nullable=True)
    unsorted_clips: so.Mapped[int] = so.mapped_column(sa.Integer, nullable=True)
    clips_without_subjects: so.Mapped[int] = so.mapped_column(sa.Integer, nullable=True)
    clips_without_themes: so.Mapped[int] = so.mapped_column(sa.Integer, nullable=True)
    clips_without_category: so.Mapped[int] = so.mapped_column(sa.Integer, nullable=True)
    clips_without_layout: so.Mapped[int] = so.mapped_column(sa.Integer, nullable=True)
    total_views: so.Mapped[int] = so.mapped_column(sa.Integer, nullable=True)
    total_upvotes: so.Mapped[int] = so.mapped_column(sa.Integer, nullable=True)
    total_verified_users: so.Mapped[int] = so.mapped_column(sa.Integer, nullable=True)
    unique_broadcasters: so.Mapped[int] = so.mapped_column(sa.Integer, nullable=True)
    unique_clippers: so.Mapped[int] = so.mapped_column(sa.Integer, nullable=True)
    
    def __repr__(self):
        return f"<Statistics id='{self.id}' date='{self.date}'>"
    
class ActivityLog(db.Model):
    id: so.Mapped[int] = so.mapped_column(sa.Integer, primary_key=True)
    table_name: so.Mapped[str] = so.mapped_column(sa.String(32), nullable=False)
    row_id: so.Mapped[int] = so.mapped_column(sa.Integer, nullable=False)
    row_name: so.Mapped[str] = so.mapped_column(sa.String(32), nullable=True, default=None)
    row_twitch_id: so.Mapped[str] = so.mapped_column(sa.String(128), nullable=True, default=None)
    timestamp: so.Mapped[datetime] =  so.mapped_column(sa.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    action: so.Mapped[str] = so.mapped_column(sa.String(16), nullable=False)
    changes: so.Mapped[str] = so.mapped_column(sa.Text, nullable=True)
    
    # Relationship to the User who performed the action
    admin_id: so.Mapped[int] = so.mapped_column(sa.ForeignKey(User.id), nullable=True)
    admin: so.Mapped['User'] = so.relationship(back_populates='activities')
    
    def __repr__(self):
        return f"<ActivityLog='{self.id}' timestamp='{self.timestamp}' action='{self.action}'>"