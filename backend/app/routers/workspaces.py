import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, EmailStr
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.council import pipeline
from app.deps import CurrentUser, DbSession, VerifiedUser, require_role
from app.models import CouncilRun, File, FileKind, Folder, Membership, Role, User, Workspace
from app.schemas import Name

router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])


class WorkspaceIn(BaseModel):
    name: Name


class WorkspaceOut(BaseModel):
    id: uuid.UUID
    name: str
    role: Role
    #: "Ask workspace" may send text to a hosted model (owner's choice, off by default)
    rag_hosted_answers: bool = False


class MemberIn(BaseModel):
    email: EmailStr
    role: Role


class MemberPatch(BaseModel):
    role: Role


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    display_name: str
    role: Role


class FolderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    parent_id: uuid.UUID | None
    name: str


class FileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    folder_id: uuid.UUID | None
    name: str
    kind: FileKind
    current_version: int | None
    updated_at: datetime


TREE_PAGE = 2000
TREE_MAX_PAGE = 5000


class TreeOut(BaseModel):
    role: Role
    # Every folder, on the first page only (no `after`); later pages carry files alone.
    folders: list[FolderOut]
    files: list[FileOut]
    # Pass as `after` to get the next page of files; None when this was the last page.
    next_after: uuid.UUID | None = None


def workspace_out(ws: Workspace, role: Role) -> WorkspaceOut:
    return WorkspaceOut(id=ws.id, name=ws.name, role=role, rag_hosted_answers=ws.rag_hosted_answers)


@router.get("", response_model=list[WorkspaceOut])
async def list_workspaces(user: CurrentUser, db: DbSession) -> list[WorkspaceOut]:
    rows = await db.execute(
        select(Workspace, Membership.role)
        .join(Membership, Membership.workspace_id == Workspace.id)
        .where(Membership.user_id == user.id)
        .order_by(Workspace.created_at)
    )
    return [workspace_out(ws, role) for ws, role in rows]


@router.post("", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
async def create_workspace(body: WorkspaceIn, user: VerifiedUser, db: DbSession) -> WorkspaceOut:
    ws = Workspace(id=uuid.uuid4(), name=body.name, owner_id=user.id)
    db.add(ws)
    await db.flush()
    db.add(Membership(workspace_id=ws.id, user_id=user.id, role=Role.owner))
    await db.commit()
    return WorkspaceOut(id=ws.id, name=ws.name, role=Role.owner)


@router.get("/{workspace_id}", response_model=WorkspaceOut)
async def get_workspace(workspace_id: uuid.UUID, user: CurrentUser, db: DbSession) -> WorkspaceOut:
    role = await require_role(db, user, workspace_id, Role.viewer)
    ws = await db.get_one(Workspace, workspace_id)
    return workspace_out(ws, role)


@router.patch("/{workspace_id}", response_model=WorkspaceOut)
async def rename_workspace(
    workspace_id: uuid.UUID, body: WorkspaceIn, user: CurrentUser, db: DbSession
) -> WorkspaceOut:
    role = await require_role(db, user, workspace_id, Role.owner)
    ws = await db.get_one(Workspace, workspace_id)
    ws.name = body.name
    await db.commit()
    return workspace_out(ws, role)


@router.delete("/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workspace(workspace_id: uuid.UUID, user: CurrentUser, db: DbSession) -> None:
    """Delete the workspace for everyone, at once and for good. Every row under it goes with it
    through the database's ON DELETE CASCADE foreign keys: memberships, folders, files and their
    states, versions, canvas scenes and search chunks, council runs and surveys. Blob bytes stay
    in storage: they are content-addressed and may back files elsewhere (as for a deleted file).
    """
    await require_role(db, user, workspace_id, Role.owner)
    # A run still vouched for by a live process would keep writing steps for rows that are gone.
    # A run whose process died (lease lapsed), or one no worker has claimed yet, does not block.
    live = await db.scalar(
        select(func.count())
        .select_from(CouncilRun)
        .where(
            CouncilRun.workspace_id == workspace_id,
            CouncilRun.status.in_(pipeline.ACTIVE),
            CouncilRun.lease_expires_at > func.now(),
        )
    )
    if live:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "A Council run is still working in this workspace. Wait for it to finish, then delete.",
        )
    await db.execute(delete(Workspace).where(Workspace.id == workspace_id))
    await db.commit()


@router.get("/{workspace_id}/tree", response_model=TreeOut)
async def get_tree(
    workspace_id: uuid.UUID,
    user: CurrentUser,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=TREE_MAX_PAGE)] = TREE_PAGE,
    after: uuid.UUID | None = None,
) -> TreeOut:
    """The workspace's folders and files, files paged by id (keyset, so a page costs the same
    however deep it is). A client that wants everything follows `next_after` until it is None."""
    role = await require_role(db, user, workspace_id, Role.viewer)
    folders: list[Folder] = []
    if after is None:
        folders = list(
            await db.scalars(
                select(Folder).where(Folder.workspace_id == workspace_id).order_by(Folder.name)
            )
        )
    query = select(File).where(File.workspace_id == workspace_id, File.deleted_at.is_(None))
    if after is not None:
        query = query.where(File.id > after)
    rows = list((await db.scalars(query.order_by(File.id).limit(limit + 1))).all())
    more = len(rows) > limit
    rows = rows[:limit]
    return TreeOut(
        role=role,
        folders=[FolderOut.model_validate(f) for f in folders],
        files=[FileOut.model_validate(f) for f in rows],
        next_after=rows[-1].id if more else None,
    )


# --- members ---------------------------------------------------------------------------


def _member_out(user: User, role: Role) -> MemberOut:
    return MemberOut(user_id=user.id, email=user.email, display_name=user.display_name, role=role)


async def _get_membership(
    db: AsyncSession, workspace_id: uuid.UUID, user_id: uuid.UUID
) -> Membership:
    membership = await db.get(Membership, (workspace_id, user_id))
    if membership is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Member not found")
    return membership


async def _guard_last_owner(db: AsyncSession, membership: Membership) -> None:
    """Refuse to demote or remove the only owner: the workspace would become unmanageable."""
    if membership.role is not Role.owner:
        return
    owners = await db.scalar(
        select(func.count())
        .select_from(Membership)
        .where(Membership.workspace_id == membership.workspace_id, Membership.role == Role.owner)
    )
    if owners <= 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "A workspace needs at least one owner")


@router.get("/{workspace_id}/members", response_model=list[MemberOut])
async def list_members(
    workspace_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> list[MemberOut]:
    await require_role(db, user, workspace_id, Role.viewer)
    rows = await db.execute(
        select(User, Membership.role)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.workspace_id == workspace_id)
        .order_by(Membership.created_at)
    )
    return [_member_out(u, role) for u, role in rows]


@router.post(
    "/{workspace_id}/members", response_model=MemberOut, status_code=status.HTTP_201_CREATED
)
async def add_member(
    workspace_id: uuid.UUID, body: MemberIn, user: VerifiedUser, db: DbSession
) -> MemberOut:
    await require_role(db, user, workspace_id, Role.owner)
    target = await db.scalar(select(User).where(User.email == body.email))
    # An address nobody has proved is not handed a workspace: someone could have registered it
    # first. It looks exactly like an address with no account, so nothing extra is revealed.
    if target is None or (get_settings().verification_required and not target.email_verified):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "No account with that email. Ask them to register first."
        )
    if await db.get(Membership, (workspace_id, target.id)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Already a member")
    db.add(Membership(workspace_id=workspace_id, user_id=target.id, role=body.role))
    await db.commit()
    return _member_out(target, body.role)


@router.patch("/{workspace_id}/members/{user_id}", response_model=MemberOut)
async def update_member(
    workspace_id: uuid.UUID, user_id: uuid.UUID, body: MemberPatch, user: CurrentUser, db: DbSession
) -> MemberOut:
    await require_role(db, user, workspace_id, Role.owner)
    membership = await _get_membership(db, workspace_id, user_id)
    if body.role is not Role.owner:
        await _guard_last_owner(db, membership)
    membership.role = body.role
    await db.commit()
    return _member_out(await db.get_one(User, user_id), body.role)


@router.delete("/{workspace_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    workspace_id: uuid.UUID, user_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> None:
    await require_role(db, user, workspace_id, Role.owner)
    membership = await _get_membership(db, workspace_id, user_id)
    await _guard_last_owner(db, membership)
    await db.delete(membership)
    await db.commit()
