@router.post(
    "/api/mail",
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


@router.get(
    "/blogs",
    response_model=paginatedBlogResponse,
    status_code=status.HTTP_200_OK,
)
@limiter.limit("60/minute")
def list_blogs(
    request: Request,
    t: list[str] | None = Query(default=None, description="Filter by tag name(s)"),
    v: int | None = Query(default=None, gt=0, description="Filter by vertical ID"),
    match: Literal["any", "all"] = Query(
        default="any",
        description="Match 'any' (OR) or 'all' (AND) when multiple tags are provided",
    ),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    filters = []

    # 1. Filter by vertical ID (via EXISTS, avoids duplicate rows)
    if v is not None:
        filters.append(blogList.tags.any(tagList.vertical_id == v))

    # 2. Filter by tag name(s) (case-insensitive, deduplicated)
    if t:
        cleaned_tags = list(
            dict.fromkeys(tag.strip().lower() for tag in t if tag.strip())
        )
        if cleaned_tags:
            if match == "all":
                for tag_name in cleaned_tags:
                    filters.append(
                        blogList.tags.any(func.lower(tagList.name) == tag_name)
                    )
            else:
                filters.append(
                    blogList.tags.any(func.lower(tagList.name).in_(cleaned_tags))
                )

    try:
        # 3. Total count for pagination metadata
        count_stmt = select(func.count(blogList.id)).where(*filters)
        total = db.execute(count_stmt).scalar_one()

        total_pages = math.ceil(total / limit) if total > 0 else 0
        offset = (page - 1) * limit

        if total == 0 or offset >= total:
            return paginatedBlogResponse(
                items=[],
                total=total,
                page=page,
                limit=limit,
                total_pages=total_pages,
                has_next=False,
            )

        # 4. Fetch current page (deterministic order + eager-load author)
        data_stmt = (
            select(blogList)
            .options(joinedload(blogList.author))
            .where(*filters)
            .order_by(blogList.created_at.desc(), blogList.id.desc())
            .offset(offset)
            .limit(limit)
        )
        blogs = db.execute(data_stmt).scalars().all()

    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch blogs. Please try again later.",
        )

    # 5. Map to summary items (first image in images[] as cover)
    items = [
        blogSummaryResponse(
            id=b.id,
            title=b.title,
            image=b.images[0] if b.images else None,
            author=blogAuthor.model_validate(b.author),
            created_at=b.created_at,
        )
        for b in blogs
    ]

    return paginatedBlogResponse(
        items=items,
        total=total,
        page=page,
        limit=limit,
        total_pages=total_pages,
        has_next=page < total_pages,
    )
