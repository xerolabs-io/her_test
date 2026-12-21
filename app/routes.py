import json
import math
from typing import Literal

import jwt
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Request, status, Query
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core import limiter, parse_student_id, settings, get_current_user, STUDENT_EMAIL_REGEX
from app.security import verify_signed_request
from app.db import get_db
from app.model import (mailingList, userProfileList, blogList, tagList,
                       verticalList, announcementList, piList, resourceList, piMatchRequestList)
from app.schema import (mailCreate, mailResponse, loginResponse, authRequest, userProfile,
                        blogCreate, blogDetailResponse, blogSummaryResponse, paginatedBlogResponse, blogAuthor,
                        verticalCreate, verticalResponse, announcementCreate, announcementResponse, tagResponse, tagCreate,
                        studentVerticalResponse, piResponse, piMatchResponse, userProfileUpdate, resourceResponse, piMatchRequestCreate,
                        piMatchRequestResponse, publicUserProfile)

from app.match import normalize_tags, fetch_gemini_embeddings, is_embedding_cache_valid, compute_match_score
from firebase_admin import auth

from google.oauth2 import id_token as google_id_token
from google.auth.transport import requests as google_requests

router = APIRouter(prefix="/api", tags=["mail", "auth", "login"])

@router.post(
    "/mail",
    response_model=mailResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("10/minute") # limit the request to 10 per minute from a single ip
def register_mail(
        request: Request,
        payload: mailCreate,
        db: Session = Depends(get_db)
):
    existing_mail = db.execute(
        select(mailingList).where(mailingList.email == payload.email)
    ).scalar_one_or_none()

    if existing_mail:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered"
        )

    record = mailingList(email=payload.email)
    db.add(record)

    try:
        db.commit()
        db.refresh(record)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered"
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Something went wrong. Please try again later."
        )

    return mailResponse(
        id=record.id,
        email=record.email,
        created_at=record.created_at,
        message="Email Registered Successfully",
    )

# Test route for testing functions and features(temporary)
@router.get(
    "/test"
)
def get_test():
    res = parse_student_id("B226045")
    return {
        "data": res
    }

@router.post("/auth/login",
             response_model=loginResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
def login_google(
        request: Request,
        payload: authRequest,
        db: Session = Depends(get_db)):

    #verify the token received in payload from frontend
    try:
        info = google_id_token.verify_oauth2_token(
            payload.id_token,
            google_requests.Request(),
            settings.GOOGLE_CLIENT_ID
        )
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired Google token.",
        )
    # check if email is verified
    if not info.get("email_verified", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Google account email is not verified.",
        )

    # regex verification
    email = info.get("email", "").strip().lower()
    if not STUDENT_EMAIL_REGEX.match(email):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access restricted: You must sign in using an official IIIT-Bh student email (bXXXXXX@iiit-bh.ac.in).",
        )

    # create/get user
    try:
        fb_user = auth.get_user_by_email(email)
    except auth.UserNotFoundError:
        fb_user = auth.create_user(
            email=email,
            email_verified=True,
            display_name=info.get("name")
        )

    student_id = email.split("@")[0].upper()
    profile = {
        "id": fb_user.uid,
        "name": fb_user.display_name,
        "email": email,
        "student_id": student_id
    }

    record = db.execute(
        select(userProfileList).where(userProfileList.id == fb_user.uid)
    ).scalar_one_or_none()

    if record is None:
        record = userProfileList(
            id=fb_user.uid,
            name=fb_user.display_name,
            email=email,
            student_id=student_id,
            public_key=payload.public_key,
        )

        db.add(record)
    else:
        record.public_key = payload.public_key

    try:
        db.commit()
        db.refresh(record)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User already registered",
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Something went wrong. Please try again later.",
        )

    # issue the jwt
    session_jwt = jwt.encode(
        {
            **profile,
            "exp": datetime.now(timezone.utc) + timedelta(seconds=settings.SESSION_EXPIRE_SECONDS)
        },
        settings.SESSION_SECRET,
        algorithm="HS256"
    )

    return loginResponse(
        access_token=session_jwt,
        expires_in=settings.SESSION_EXPIRE_SECONDS,
        user=userProfile.model_validate(record)
    )

# route : blog create
@router.post(
    "/blogs",
    response_model=blogDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("10/hour")
def create_blog(
        request: Request,
        payload: blogCreate,
        current_user: dict = Depends(verify_signed_request),
        db: Session = Depends(get_db)
):
    # verification of the user
    author_id = current_user.get("id")
    if not author_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid session payload."
        )

    author = db.execute(
        select(userProfileList).where(userProfileList.id == author_id)
    ).scalar_one_or_none()

    if author is None:
        raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="User not found."
        )

    # validate all the requested tag
    requested_lower = [t.lower() for t in payload.tags]
    found_tags = (
        db.execute(
            select(tagList).where(func.lower(tagList.name).in_(requested_lower))
        ).scalars()
        .all()
    )

    found_lower = {tag.name.lower() for tag in found_tags}
    missing_tags = [t for t in payload.tags if t.lower() not in found_lower]

    if missing_tags:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown tag(s): {', '.join(missing_tags)}",
        )

    # convert the http url links into strings
    image_urls = [str(url) for url in payload.images] if payload.images else None

    record = blogList(
        title=payload.title,
        article=payload.article,
        images=image_urls,
        author_id=author.id,
        tags=list(found_tags)
    )

    db.add(record)

    try:
        db.commit()
        db.refresh(record)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to publish blog. Please try again later.",
        )

    return blogDetailResponse.model_validate(record)

@router.get(
    "/blogs/{blog_id}",
    response_model=blogDetailResponse,
    status_code=status.HTTP_200_OK,
)
@limiter.limit("60/minute")
def get_blog_by_id(
        request: Request,
        blog_id: int,
        # current_user: dict = Depends(get_current_user), un-comment it to add route protection
        db: Session = Depends(get_db),
):
    if blog_id <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid blog id."
        )

    db_query = (
        select(blogList).options(
            joinedload(blogList.author),
            selectinload(blogList.tags)
        ).where(blogList.id == blog_id)
    )

    try:
        record = db.execute(db_query).scalar_one_or_none()
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch blog. Please try again later.",
        )

    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Blog not found."
        )

    return blogDetailResponse.model_validate(record)

@router.delete(
    "/blogs/{blog_id}",
    status_code=status.HTTP_200_OK,
)
@limiter.limit("20/hour")
def delete_blog(
    request: Request,
    blog_id: int,
    current_user: dict = Depends(verify_signed_request),
    db: Session = Depends(get_db),
):
    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid session payload.",
        )

    if blog_id <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid blog id.",
        )

    try:
        record = db.execute(
            select(blogList).where(blogList.id == blog_id)
        ).scalar_one_or_none()
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch blog. Please try again later.",
        )

    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Blog not found.",
        )

    # Ensure only the blog's author can delete it
    if record.author_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to delete this blog.",
        )

    try:
        db.delete(record)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete blog. Please try again later.",
        )

    return {"message": "Blog deleted successfully."}

@router.get(
    "/blogs",
    response_model=paginatedBlogResponse,
    status_code=status.HTTP_200_OK,
)
@limiter.limit("60/minute")
def list_blogs(
        request: Request,
        t: list[str] | None = Query(default=None, description="Filter by tag names."),
        v: list[int] | None = Query(default=None, description="Filter by vertical id(s)."),
        author_id: str | None = Query(default=None, min_length=1, max_length=128),
        match: Literal["any", "all"] = Query(
            default="any",
            description="Match 'any' (OR) or 'all' (AND) when multiple tags are provided"
        ),
        page: int = Query(default=1, ge=1),
        limit: int = Query(default=10, ge=1, le=50),
        db: Session = Depends(get_db),
):
    filters = []

    if author_id is not None:
        cleaned_author_id = author_id.strip()
        if not cleaned_author_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="author_id cannot be empty.",
            )
        filters.append(blogList.author_id == cleaned_author_id)

    if v:
        if any(vid <= 0 for vid in v):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Vertical IDs must be positive integers.",
            )
        filters.append(blogList.tags.any(tagList.verticals.any(verticalList.id.in_(v))))

    if t:
        cleaned_tags = list(
            dict.fromkeys(tag.strip().lower() for tag in t if tag.strip())
        )
        if cleaned_tags:
            if match == "all":
                for tag_name in cleaned_tags:
                    filters.append(blogList.tags.any(func.lower(tagList.name) == tag_name))
            else:
                filters.append(blogList.tags.any(func.lower(tagList.name).in_(cleaned_tags)))

    try:
        db_query = (
            select(func.count(blogList.id)).where(*filters)
        )

        total = db.execute(db_query).scalar_one()

        total_pages = math.ceil(total / limit) if total > 0 else 0
        offset = (page - 1) * limit

        # handler if user enters more than expected pages
        if total == 0 or offset >= total:
            return paginatedBlogResponse(
                items=[],
                total=total,
                page=page,
                limit=limit,
                total_pages=total_pages,
                has_next=False,
            )

        # fetch current page
        data_query = (
            select(blogList).options(
                joinedload(blogList.author),
                selectinload(blogList.tags),
            ).where(*filters)
            .order_by(blogList.created_at.desc(),blogList.id.desc())
            .offset(offset)
            .limit(limit)
        )

        blogs = db.execute(data_query).scalars().all()

    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch blogs. Please try again later.",
        )

    items = [
        blogSummaryResponse(
            id=b.id,
            title=b.title,
            image=b.images[0] if b.images else None,
            tags=[tag.name for tag in b.tags],
            author=blogAuthor.model_validate(b.author),
            created_at=b.created_at
        )
        for b in blogs
    ]

    return paginatedBlogResponse(
        items=items,
        total=total,
        page=page,
        limit=limit,
        total_pages=total_pages,
        has_next=page < total_pages
    )

@router.get(
    "/auth/me",
    response_model=userProfile,
    status_code=status.HTTP_200_OK,
)
@limiter.limit("60/minute")
def get_my_profile(
        request: Request,
        current_user: dict = Depends(verify_signed_request),
        db: Session = Depends(get_db),
):
    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
        )
    try:
        record = db.execute(
            select(userProfileList).where(userProfileList.id == user_id)
        ).scalar_one_or_none()
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch user profile. Please try again later.",
        )

    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User profile not found."
        )

    return userProfile.model_validate(record)

@router.patch(
    "/auth/me",
    response_model=userProfile,
    status_code=status.HTTP_200_OK,
)
@limiter.limit("20/minute")
def update_my_profile(
    request: Request,
    payload: userProfileUpdate,
    current_user: dict = Depends(verify_signed_request),
    db: Session = Depends(get_db),
):
    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
        )

    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No fields provided to update.",
        )

    # Reject explicit null for `name` since user_profiles.name is NOT NULL
    if "name" in updates and updates["name"] is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Name cannot be null.",
        )

    try:
        record = db.execute(
            select(userProfileList).where(userProfileList.id == user_id)
        ).scalar_one_or_none()
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch user profile. Please try again later.",
        )

    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User profile not found.",
        )

    # Validate & canonicalize verticals against the verticals table
    if "verticals" in updates and updates["verticals"] is not None:
        req_lower = [v.lower() for v in updates["verticals"]]

        found_verticals = (
            db.execute(
                select(verticalList).where(func.lower(verticalList.name).in_(req_lower))
            )
            .scalars()
            .all()
        )

        found_map = {v.name.lower(): v.name for v in found_verticals}

        missing = [v for v in updates["verticals"] if v.lower() not in found_map]

        if missing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unknown vertical(s): {', '.join(missing)}",
            )

        updates["verticals"] = [found_map[v.lower()] for v in updates["verticals"]]

    # Serialize profile_link HttpUrl items to plain strings for MySQL JSON
    if "profile_link" in updates and updates["profile_link"] is not None:
        updates["profile_link"] = [
            {"name": item["name"], "link": str(item["link"])}
            for item in updates["profile_link"]
        ]

    # Reset cached embeddings if tags changed so /api/pi/match refreshes cleanly
    if "tags" in updates and updates["tags"] != record.tags:
        record.tag_embeddings = None

    for field, value in updates.items():
        setattr(record, field, value)

    try:
        db.commit()
        db.refresh(record)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update profile. Please try again later.",
        )

    return userProfile.model_validate(record)

@router.post(
    "/verticals",
    response_model=verticalResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("10/hour")
def create_vertical(
    request: Request,
    payload: verticalCreate,
    current_user: dict = Depends(verify_signed_request),  # TODO: restrict to admin role before production
    db: Session = Depends(get_db),
):
    if not current_user.get("id"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid session payload.",
        )

    # 1. Check if vertical name already exists (case-insensitive)
    existing_vertical = db.execute(
        select(verticalList).where(func.lower(verticalList.name) == payload.name.lower())
    ).scalar_one_or_none()

    if existing_vertical is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Vertical with this name already exists.",
        )

    # 2. If initial tags were provided, verify none already belong to another vertical
    tag_objects: list[tagList] = []
    if payload.tags:
        requested_lower = [t.lower() for t in payload.tags]
        existing_tags = (
            db.execute(
                select(tagList).where(func.lower(tagList.name).in_(requested_lower))
            )
            .scalars()
            .all()
        )
        existing_map = {tag.name.lower(): tag for tag in existing_tags}

        for t in payload.tags:
            existing = existing_map.get(t.lower())
            if existing is not None:
                # Already exists -> reuse it so it now belongs to its old vertical(s) AND this new one
                tag_objects.append(existing)
            else:
                # Brand new -> insert into tags table
                tag_objects.append(tagList(name=t))

    # 3. Create vertical (+ any initial tags) atomically
    record = verticalList(
        name=payload.name,
        gradient=payload.gradient,
        icon_name=payload.icon_name,
        lead=payload.lead,
        lead_profile=str(payload.lead_profile) if payload.lead_profile else None,
        description=payload.description,
        tags=tag_objects,
    )
    db.add(record)

    try:
        db.commit()
        db.refresh(record)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Vertical or tag already exists.",
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create vertical. Please try again later.",
        )

    return verticalResponse.model_validate(record)

@router.get(
    "/verticals",
    response_model=list[verticalResponse],
    status_code=status.HTTP_200_OK,
)
@limiter.limit("60/minute")
def list_verticals(
    request: Request,
    db: Session = Depends(get_db),
):
    db_query = (
        select(verticalList)
        .options(selectinload(verticalList.tags))
        .order_by(verticalList.id.asc())
    )

    try:
        verticals = db.execute(db_query).scalars().all()
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch verticals. Please try again later.",
        )

    return [verticalResponse.model_validate(v) for v in verticals]

@router.post(
    "/announcement",
    response_model=announcementResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("10/hour")
def create_announcement(
    request: Request,
    payload: announcementCreate,
    current_user: dict = Depends(verify_signed_request),  # TODO: restrict to admin role before production
    db: Session = Depends(get_db),
):
    if not current_user.get("id"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid session payload.",
        )

    record = announcementList(
        title=payload.title,
        desc=payload.desc,
        date=payload.date if payload.date is not None else datetime.now(timezone.utc),
        link=str(payload.link) if payload.link else None,
    )
    db.add(record)

    try:
        db.commit()
        db.refresh(record)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create announcement. Please try again later.",
        )

    return announcementResponse.model_validate(record)


@router.get(
    "/announcement",
    response_model=list[announcementResponse],
    status_code=status.HTTP_200_OK,
)
@limiter.limit("60/minute")
def list_announcements(
    request: Request,
    db: Session = Depends(get_db),
):
    db_query = (
        select(announcementList)
        .order_by(announcementList.date.desc(), announcementList.id.desc())
    )

    try:
        records = db.execute(db_query).scalars().all()
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch announcements. Please try again later.",
        )

    return [announcementResponse.model_validate(r) for r in records]

@router.delete(
    "/announcement/{announcement_id}",
    status_code=status.HTTP_200_OK,
)
@limiter.limit("20/hour")
def delete_announcement(
    request: Request,
    announcement_id: int,
    current_user: dict = Depends(verify_signed_request),  # TODO: restrict to admin role before production
    db: Session = Depends(get_db),
):
    if not current_user.get("id"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid session payload.",
        )

    if announcement_id <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid announcement id.",
        )

    try:
        record = db.execute(
            select(announcementList).where(announcementList.id == announcement_id)
        ).scalar_one_or_none()
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch announcement. Please try again later.",
        )

    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Announcement not found.",
        )

    try:
        db.delete(record)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete announcement. Please try again later.",
        )

    return {"message": "Announcement deleted successfully."}

@router.post(
    "/tags",
    response_model=tagResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("20/hour")
def create_tag(
    request: Request,
    payload: tagCreate,
    current_user: dict = Depends(verify_signed_request),  # TODO: restrict to admin role before production
    db: Session = Depends(get_db),
):
    if not current_user.get("id"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid session payload.",
        )

    # 1. Check duplicate tag name (case-insensitive)
    existing_tag = db.execute(
        select(tagList).where(func.lower(tagList.name) == payload.name.lower())
    ).scalar_one_or_none()

    if existing_tag is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Tag with this name already exists.",
        )

    # 2. Validate vertical IDs if provided
    found_verticals: list[verticalList] = []
    if payload.vertical_ids:
        found_verticals = (
            db.execute(
                select(verticalList).where(verticalList.id.in_(payload.vertical_ids))
            )
            .scalars()
            .all()
        )
        found_ids = {v.id for v in found_verticals}
        missing_ids = [str(vid) for vid in payload.vertical_ids if vid not in found_ids]
        if missing_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unknown vertical ID(s): {', '.join(missing_ids)}",
            )

    # 3. Create tag & link verticals atomically
    record = tagList(
        name=payload.name,
        verticals=list(found_verticals))

    db.add(record)

    try:
        db.commit()
        db.refresh(record)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Tag with this name already exists.",
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create tag. Please try again later.",
        )

    return tagResponse.model_validate(record)


@router.get(
    "/tags",
    response_model=list[tagResponse],
    status_code=status.HTTP_200_OK,
)
@limiter.limit("60/minute")
def list_tags(
    request: Request,
    v: int | None = Query(default=None, gt=0, description="Optional vertical ID filter."),
    db: Session = Depends(get_db),
):
    db_query = select(tagList)
    if v is not None:
        db_query = db_query.where(tagList.verticals.any(verticalList.id == v))

    db_query = db_query.order_by(tagList.name.asc(), tagList.id.asc())

    try:
        records = db.execute(db_query).scalars().all()
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch tags. Please try again later.",
        )

    return [tagResponse.model_validate(r) for r in records]

@router.get(
    "/verticals/{vertical_id}/students",
    response_model=list[studentVerticalResponse],
    status_code=status.HTTP_200_OK,
)
@limiter.limit("60/minute")
def list_students_by_vertical(
    request: Request,
    vertical_id: int,
    current_user: dict = Depends(verify_signed_request),  # uncomment if only logged-in students should view this
    db: Session = Depends(get_db),
):
    if vertical_id <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid vertical id.",
        )

    try:
        vertical = db.execute(
            select(verticalList).where(verticalList.id == vertical_id)
        ).scalar_one_or_none()
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch vertical. Please try again later.",
        )

    if vertical is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vertical not found.",
        )

    db_query = (
        select(userProfileList)
        .where(
            userProfileList.is_core == True,
            func.json_contains(
                userProfileList.verticals,
                json.dumps(vertical.name),
            )
            == 1
        )
        .order_by(userProfileList.name.asc())
    )

    try:
        students = db.execute(db_query).scalars().all()
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch students. Please try again later.",
        )

    result: list[studentVerticalResponse] = []

    for s in students:
        branch = None
        year = None
        if s.student_id:
            try:
                parsed = parse_student_id(s.student_id)
                branch = parsed["branch"]
                year = parsed["batch"]
            except ValueError:
                pass

        result.append(
            studentVerticalResponse(
                id=s.id,
                name=s.name,
                student_id=s.student_id,
                email=s.email,
                branch=branch,
                year=year,
                tags=s.tags,
                verticals=s.verticals,
            )
        )

    return result

@router.get(
    "/match",
    response_model=list[piMatchResponse],
    status_code=status.HTTP_200_OK,
)
@limiter.limit("30/minute")
def match_pis(
    request: Request,
    accepting_only: bool = Query(default=True),
    min_score: float = Query(default=0.0, ge=0.0, le=1.0),
    limit: int = Query(default=20, ge=1, le=50),
    current_user: dict = Depends(verify_signed_request),
    db: Session = Depends(get_db),
):
    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid session payload.",
        )

    student = db.execute(
        select(userProfileList).where(userProfileList.id == user_id)
    ).scalar_one_or_none()

    if student is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User profile not found.",
        )

    student_norm = normalize_tags(student.tags)
    if not student_norm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Add research tags to your profile before running matchmaking.",
        )

    stmt = select(piList)
    if accepting_only:
        stmt = stmt.where(piList.accepting == True)

    pis = db.execute(stmt).scalars().all()

    # 1. Find which tags need fresh embeddings (student + any new/edited PIs)
    tags_to_embed: set[str] = set()
    student_needs_update = not is_embedding_cache_valid(
        student.tag_embeddings, student_norm
    )
    if student_needs_update:
        tags_to_embed.update(student_norm)

    pi_norm_map: dict[int, list[str]] = {}
    stale_pis: list[piList] = []

    for pi in pis:
        p_norm = normalize_tags(pi.tags)
        if not p_norm:
            continue
        pi_norm_map[pi.id] = p_norm
        if not is_embedding_cache_valid(pi.tag_embeddings, p_norm):
            stale_pis.append(pi)
            tags_to_embed.update(p_norm)

    # 2. Fetch missing embeddings in one batch & persist to DB
    if tags_to_embed:
        new_vectors = fetch_gemini_embeddings(sorted(tags_to_embed))

        if student_needs_update:
            student.tag_embeddings = {
                "tags": student_norm,
                "vectors": [new_vectors[t] for t in student_norm],
            }

        for pi in stale_pis:
            p_norm = pi_norm_map[pi.id]
            pi.tag_embeddings = {
                "tags": p_norm,
                "vectors": [new_vectors[t] for t in p_norm],
            }

        try:
            db.commit()
        except SQLAlchemyError:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to save tag embeddings.",
            )

    # 3. Score & sort PIs
    student_vectors = student.tag_embeddings["vectors"]
    matches: list[piMatchResponse] = []

    for pi in pis:
        if pi.id not in pi_norm_map or not pi.tag_embeddings:
            continue
        score = compute_match_score(student_vectors, pi.tag_embeddings["vectors"])
        if score >= min_score:
            pi_data = piResponse.model_validate(pi).model_dump()
            matches.append(piMatchResponse(**pi_data, score=score))

    matches.sort(key=lambda m: m.score, reverse=True)
    return matches[:limit]


@router.get(
    "/pi",
    response_model=list[piResponse],
    status_code=status.HTTP_200_OK,
)
@limiter.limit("60/minute")
def list_pis(
    request: Request,
    accepting_only: bool | None = Query(default=None),
    db: Session = Depends(get_db),
):
    db_query = select(piList).order_by(piList.name.asc())
    if accepting_only is True:
        stmt = db_query.where(piList.accepting == True)
    elif accepting_only is False:
        stmt = db_query.where(piList.accepting == False)

    try:
        records = db.execute(db_query).scalars().all()
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch PIs. Please try again later.",
        )

    return [piResponse.model_validate(r) for r in records]

@router.post(
    "/pi/requests",
    response_model=piMatchRequestResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("10/hour")
def create_pi_match_request(
    request: Request,
    payload: piMatchRequestCreate,
    current_user: dict = Depends(verify_signed_request),
    db: Session = Depends(get_db),
):
    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid session payload.",
        )

    # 1. Load student & PI from DB (never trust student_id or pi_name from client)
    student = db.execute(
        select(userProfileList).where(userProfileList.id == user_id)
    ).scalar_one_or_none()
    if student is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User profile not found.",
        )

    pi = db.execute(
        select(piList).where(piList.id == payload.pi_id)
    ).scalar_one_or_none()
    if pi is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="PI not found.",
        )

    if not pi.accepting:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This PI is currently not accepting student requests.",
        )

    # there are three types of status for now ->
    #     1. pending
    #     2. forwarded
    #     3. rejected

    # 2. Prevent duplicate pending requests from the same student to the same PI
    existing = db.execute(
        select(piMatchRequestList).where(
            piMatchRequestList.user_id == student.id,
            piMatchRequestList.pi_id == pi.id,
            piMatchRequestList.status == "pending",
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You already have a pending request for this PI.",
        )

    # 3. Store request for admin review
    record = piMatchRequestList(
        user_id=student.id,
        user_student_id=student.student_id,
        pi_id=pi.id,
        pi_name=pi.name,
        request_details=payload.request_details,
        status="pending",
    )
    db.add(record)

    try:
        db.commit()
        db.refresh(record)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to submit request. Please try again later.",
        )

    return piMatchRequestResponse.model_validate(record)


@router.get(
    "/pi/requests/me",
    response_model=list[piMatchRequestResponse],
    status_code=status.HTTP_200_OK,
)
@limiter.limit("60/minute")
def list_my_pi_requests(
    request: Request,
    current_user: dict = Depends(verify_signed_request),
    db: Session = Depends(get_db),
):
    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid session payload.",
        )

    db_query = (
        select(piMatchRequestList)
        .where(piMatchRequestList.user_id == user_id)
        .order_by(piMatchRequestList.created_at.desc(), piMatchRequestList.id.desc())
    )

    try:
        records = db.execute(db_query).scalars().all()
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch your requests. Please try again later.",
        )

    return [piMatchRequestResponse.model_validate(r) for r in records]

@router.get(
    "/resources",
    response_model=list[resourceResponse],
    status_code=status.HTTP_200_OK,
)
@limiter.limit("60/minute")
def list_resources(
    request: Request,
    db: Session = Depends(get_db),
):
    db_query = select(resourceList).order_by(resourceList.id.asc())

    try:
        records = db.execute(db_query).scalars().all()
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch resources. Please try again later.",
        )

    return [resourceResponse.model_validate(r) for r in records]

@router.get(
    "/users/{student_id}",
    response_model=publicUserProfile,
    status_code=status.HTTP_200_OK,
)
@limiter.limit("60/minute")
def get_user_by_student_id(
    request: Request,
    student_id: str,
    current_user: dict = Depends(verify_signed_request),  # uncomment if profiles should be login-only
    db: Session = Depends(get_db),
):
    cleaned_id = student_id.strip().upper()
    if not cleaned_id or len(cleaned_id) > 50:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid student id.",
        )

    try:
        record = db.execute(
            select(userProfileList).where(userProfileList.student_id == cleaned_id)
        ).scalar_one_or_none()
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch user profile. Please try again later.",
        )

    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student not found.",
        )

    return publicUserProfile(
        id=record.id,
        name=record.name,
        student_id=record.student_id,
        desc=record.desc,
        profile_link=record.profile_link,
        tags=record.tags,
        verticals=record.verticals,
        created_at=record.created_at,
    )