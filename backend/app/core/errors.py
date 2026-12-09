from typing import Any


class AppError(Exception):
    status_code = 400
    code = "bad_request"
    message = "So'rov noto'g'ri."

    def __init__(self, message: str | None = None, *, code: str | None = None, details: dict[str, Any] | None = None):
        self.message = message or self.message
        self.code = code or self.code
        self.details = details or {}
        super().__init__(self.message)

    def to_dict(self) -> dict[str, Any]:
        body: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            body["details"] = self.details
        return body


class AuthError(AppError):
    status_code = 401
    code = "unauthorized"
    message = "Avtorizatsiyadan o'tilmadi. Ilovani Telegram orqali qayta oching."


class ForbiddenError(AppError):
    status_code = 403
    code = "forbidden"
    message = "Bu amalni bajarishga ruxsat yo'q."


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"
    message = "Ma'lumot topilmadi."


class ConflictError(AppError):
    status_code = 409
    code = "conflict"
    message = "Bu amalni hozir bajarib bo'lmaydi."


class ValidationFailedError(AppError):
    status_code = 422
    code = "validation_failed"
    message = "Kiritilgan ma'lumotlar noto'g'ri."


class RateLimitedError(AppError):
    status_code = 429
    code = "rate_limited"
    message = "Juda ko'p urinish. Birozdan so'ng qayta urinib ko'ring."
