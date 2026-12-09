from sqlalchemy import BigInteger, Boolean, Identity, String, false
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin
from app.models.enums import UserRole, pg_enum


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False)
    telegram_username: Mapped[str | None] = mapped_column(String(64))
    language_code: Mapped[str | None] = mapped_column(String(16))
    first_name: Mapped[str | None] = mapped_column(String(64))
    last_name: Mapped[str | None] = mapped_column(String(64))
    phone_number: Mapped[str | None] = mapped_column(String(20))
    phone_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    role: Mapped[UserRole | None] = mapped_column(pg_enum(UserRole, "user_role"))
    can_receive_messages: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())

    @property
    def full_name(self) -> str:
        return " ".join(part for part in (self.first_name, self.last_name) if part)

    @property
    def has_basic_profile(self) -> bool:
        return bool(self.first_name and self.last_name and self.phone_number)
