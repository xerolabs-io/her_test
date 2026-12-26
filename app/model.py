from datetime import datetime, timezone
from sqlalchemy import DateTime, Integer, String, func, Text, ForeignKey, JSON, Table, Column, Index, Boolean
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

class mailingList(Base):
    __tablename__ = 'interested_emails'
    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    email: Mapped[str] = mapped_column(
        String(255), unique=True, index=True, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda : datetime.now(timezone.utc),
        server_default=func.now(),
        nullable=False
    )

class userProfileList(Base):
    __tablename__ = "user_profiles"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str | None] = mapped_column(String(100), nullable=False)

    email: Mapped[str] = mapped_column(
        String(255), unique=True, index=True, nullable=False
    )

    student_id: Mapped[str | None] = mapped_column(String(50), nullable=False)
    branch: Mapped[str | None] = mapped_column(String(50), nullable=True, default=None)

    desc: Mapped[str | None] = mapped_column("description", Text, nullable=True)
    profile_link: Mapped[list[dict[str, str]] | None] = mapped_column(JSON, nullable=True, default=None)

    tags: Mapped[list[str] | None] = mapped_column(
        JSON, nullable=True, default=None
    )
    verticals: Mapped[list[str] | None] = mapped_column(
        JSON, nullable=True, default=None
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
        nullable=False,
    )

    blogs: Mapped[list["blogList"]] = relationship(
        back_populates="author", cascade="all, delete-orphan"
    )

    is_core: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, index=True
    )

    public_key: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)

    tag_embeddings: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)

# many-to-many relationship between blogs and tags
blogTags = Table(
    "blog_tags",
    Base.metadata,
    Column(
        "blog_id",
        Integer,
        ForeignKey("blogs.id", ondelete="CASCADE"),
        primary_key=True
    ),
    Column(
        "tag_id",
        Integer,
        ForeignKey("tags.id", ondelete="CASCADE"),
        primary_key=True
    )
)

verticalTags = Table(
    "vertical_tags",
    Base.metadata,
    Column(
        "vertical_id",
        Integer,
        ForeignKey("verticals.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "tag_id",
        Integer,
        ForeignKey("tags.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)

class verticalList(Base):
    __tablename__ = "verticals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)

    gradient: Mapped[str] = mapped_column(String(255), nullable=False)
    icon_name: Mapped[str] = mapped_column(String(100), nullable=False)

    lead: Mapped[str] = mapped_column(String(100), nullable=False)
    lead_profile: Mapped[str | None] = mapped_column(String(500), nullable=True, default=None)
    description: Mapped[str] = mapped_column(Text, nullable=False)

    tags: Mapped[list["tagList"]] = relationship(
        secondary=verticalTags, back_populates="verticals"
    )

class tagList(Base):
    __tablename__ = "tags"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)

    verticals: Mapped[list["verticalList"]] = relationship(
        secondary=verticalTags, back_populates="tags"
    )

    blogs: Mapped[list["blogList"]] = relationship(
        secondary=blogTags, back_populates="tags"
    )

class blogList(Base):
    __tablename__ = "blogs"
    __table_args__ = (Index("ix_blogs_created_id", "created_at", "id"),
                      Index("ix_blogs_author_created_id", "author_id", "created_at", "id")
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )

    title: Mapped[str] = mapped_column(Text, nullable=False)
    article: Mapped[str] = mapped_column(Text, nullable=False)

    images: Mapped[list[str] | None] = mapped_column(
        JSON, nullable=True, default=None
    )

    author_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("user_profiles.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    # add tags
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
        nullable=False,
    )

    author: Mapped["userProfileList"] = relationship(back_populates="blogs")
    tags: Mapped[list["tagList"]] = relationship(
        secondary=blogTags, back_populates="blogs"
    )

class announcementList(Base):
    __tablename__ = "announcements"
    __table_args__ = (Index("ix_announcements_date_id", "date", "id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    desc: Mapped[str] = mapped_column("description", Text, nullable=False)
    date: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
        nullable=False,
    )
    link: Mapped[str | None] = mapped_column(String(500), nullable=True, default=None)

class piList(Base):
    __tablename__ = "pi"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    tags: Mapped[list[str] | None] = mapped_column(JSON, nullable=True, default=None)
    vertical: Mapped[list[str] | None] = mapped_column(JSON, nullable=True, default=None)
    institution: Mapped[str] = mapped_column(String(200), index=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    accepting: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False, index=True
    )
    profile_link: Mapped[str | None] = mapped_column(
        String(500), nullable=True, default=None
    )
    email: Mapped[str | None] = mapped_column(
        String(255), unique=True, index=True, nullable=True, default=None
    )
    tag_embeddings: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
        nullable=False,
    )

class resourceList(Base):
    __tablename__ = "resources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150), index=True, nullable=False)
    desc: Mapped[str] = mapped_column("description", Text, nullable=False)
    icon_name: Mapped[str] = mapped_column(String(100), nullable=False)
    link: Mapped[str] = mapped_column(String(500), nullable=False)
    gradient: Mapped[str] = mapped_column(String(255), nullable=False)

class piMatchRequestList(Base):
    __tablename__ = "pi_match_requests"
    __table_args__ = (
        Index("ix_pi_req_user_pi_status", "user_id", "pi_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("user_profiles.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    user_student_id: Mapped[str] = mapped_column(String(50), nullable=False)
    pi_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("pi.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    pi_name: Mapped[str] = mapped_column(String(120), nullable=False)
    request_details: Mapped[dict | str | None] = mapped_column(
        JSON, nullable=True, default=None
    )
    status: Mapped[str] = mapped_column(
        String(20), default="pending", nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
        nullable=False,
    )