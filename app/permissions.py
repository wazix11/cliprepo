from dataclasses import dataclass
from typing import Optional

@dataclass(frozen=True)
class ModelPermissions:
    can_create: bool = False
    create_url: Optional[str] = None
    can_view: bool = False
    can_edit: bool = False

def has_min_rank(user, rank):
    return (
        user is not None
        and getattr(user, "is_authenticated", False)
        and getattr(user, "rank_id", 0) >= rank
    )