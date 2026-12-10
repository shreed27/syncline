import firebase_admin
from firebase_admin import auth, firestore
from fastapi import Header, HTTPException

from . import settings

_app = firebase_admin.initialize_app(options={"projectId": settings.FIREBASE_PROJECT_ID} if settings.FIREBASE_PROJECT_ID else None)
db = firestore.client()


class User:
    def __init__(self, claims: dict):
        self.uid: str = claims["uid"]
        self.email: str = claims.get("email", "")
        self.name: str = claims.get("name", "")
        self.picture: str | None = claims.get("picture")


def current_user(authorization: str = Header(default="")) -> User:
    """FastAPI dependency: the signed-in user from the Firebase ID token."""
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(401, "Sign in to continue.")
    try:
        return User(auth.verify_id_token(token))
    except Exception:
        raise HTTPException(401, "Your session expired. Sign in again.")


def workspace_for(user: User, workspace_id: str, roles=("owner", "admin", "member")):
    """The workspace doc ref and data, if the user is a member with one of `roles`."""
    if not workspace_id:
        raise HTTPException(400, "Missing workspace.")
    ref = db.collection("workspaces").document(workspace_id)
    snap = ref.get()
    data = snap.to_dict() if snap.exists else None
    if not data or data.get("members", {}).get(user.uid) not in roles:
        raise HTTPException(403, "You don't have access to this workspace.")
    return ref, data
