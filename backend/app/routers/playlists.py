import uuid
from typing import List

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, delete, func, select

from app.db import get_session
from app.dependencies import get_current_user
from app.models import Playlist, PlaylistTrack, Track, User
from app.services.track_service import (
    apply_is_liked_flags,
    backfill_thumbnails,
    ensure_track_exists,
    public_track,
)
from app.utils.logger import setup_logger

_logger = setup_logger(__name__)

router = APIRouter(prefix="/playlists", tags=["playlists"])

@router.get("", response_model=List[dict])
def get_playlists(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user)
) -> List[dict]:
    """
    Fetch all playlists owned by the current user.
    """
    statement = select(Playlist).where(Playlist.owner_id == current_user.id)
    playlists = session.exec(statement).all()
    return [p.model_dump() for p in playlists]

@router.post("")
def create_playlist(
    name: str = Form(...),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user)
) -> dict:
    """
    Create a new playlist for the current user.
    """
    new_playlist = Playlist(
        id=str(uuid.uuid4()),
        name=name,
        owner_id=current_user.id
    )
    session.add(new_playlist)
    session.commit()
    session.refresh(new_playlist)
    return new_playlist.model_dump()

@router.post("/{playlist_id}/tracks")
def add_track_to_playlist(
    playlist_id: str,
    track_id: str = Form(...),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user)
) -> dict:
    """
    Add a track to a specific playlist; adding it again changes nothing.
    """
    playlist = session.exec(select(Playlist).where(
        Playlist.id == playlist_id,
        Playlist.owner_id == current_user.id
    )).first()

    if not playlist:
        raise HTTPException(status_code=404, detail="Playlist not found")

    track = ensure_track_exists(session, track_id)
    if not track:
        raise HTTPException(status_code=404, detail="Track could not be found or indexed.")

    if session.get(PlaylistTrack, (playlist_id, track.id)):
        return {"status": "exists"}

    last_pos = session.exec(
        select(func.max(PlaylistTrack.position)).where(PlaylistTrack.playlist_id == playlist_id)
    ).one()
    next_pos = 0 if last_pos is None else last_pos + 1
    session.add(PlaylistTrack(playlist_id=playlist_id, track_id=track.id, position=next_pos))
    try:
        session.commit()
    except IntegrityError:
        session.rollback()  # A second request added the same track in the meantime.
        return {"status": "exists"}
    return {"status": "success"}

@router.delete("/{playlist_id}/tracks/{track_id}")
def delete_track_from_playlist(
    playlist_id: str,
    track_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user)
) -> dict:
    """
    Remove a track from a specific playlist.
    """
    playlist = session.exec(select(Playlist).where(
        Playlist.id == playlist_id,
        Playlist.owner_id == current_user.id
    )).first()

    if not playlist:
        raise HTTPException(status_code=404, detail="Playlist not found")

    track = ensure_track_exists(session, track_id)
    if not track:
        raise HTTPException(status_code=404, detail="Track could not be resolved.")

    statement = select(PlaylistTrack).where(
        PlaylistTrack.playlist_id == playlist_id,
        PlaylistTrack.track_id == track.id
    )
    relation = session.exec(statement).first()

    if not relation:
        raise HTTPException(status_code=404, detail="Track not in playlist")

    session.delete(relation)
    session.commit()
    return {"status": "success"}

@router.get("/{playlist_id}/tracks")
def get_playlist_tracks(
    playlist_id: str,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user)
) -> List[dict]:
    """
    Fetch all tracks in a specific playlist, ordered by position.
    """
    playlist = session.exec(select(Playlist).where(
        Playlist.id == playlist_id,
        Playlist.owner_id == current_user.id
    )).first()

    if not playlist:
        raise HTTPException(status_code=404, detail="Playlist not found")

    statement = (
        select(Track, PlaylistTrack.position)
        .join(PlaylistTrack)
        .where(col(PlaylistTrack.playlist_id) == playlist_id)
        .order_by(col(PlaylistTrack.position))
    )
    result = session.exec(statement).all()

    tracks_list = [public_track(track, playlist_position=position) for track, position in result]
    missing = [
        track.remote_id for track, _ in result
        if track.source_type == "youtube" and not track.thumbnail and track.remote_id
    ]
    if missing:
        background_tasks.add_task(backfill_thumbnails, missing)

    apply_is_liked_flags(session, current_user, tracks_list)
    return tracks_list

@router.delete("/{playlist_id}")
def delete_playlist(
    playlist_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user)
) -> dict:
    """
    Delete a user's playlist.
    """
    playlist = session.exec(select(Playlist).where(
        Playlist.id == playlist_id,
        Playlist.owner_id == current_user.id
    )).first()

    if not playlist:
        raise HTTPException(status_code=404, detail="Playlist not found")

    session.execute(delete(PlaylistTrack).where(col(PlaylistTrack.playlist_id) == playlist_id))
    session.delete(playlist)
    session.commit()
    return {"status": "success"}
