from app.core.errors import ConflictError
from app.models import RideStatus

S = RideStatus

ALLOWED_TRANSITIONS: dict[RideStatus, frozenset[RideStatus]] = {
    S.SEARCHING: frozenset({S.OFFERED, S.NO_DRIVERS, S.CANCELLED, S.EXPIRED}),
    S.OFFERED: frozenset({S.SEARCHING, S.ACCEPTED, S.CANCELLED, S.EXPIRED}),
    S.ACCEPTED: frozenset({S.ARRIVED, S.CANCELLED}),
    S.ARRIVED: frozenset({S.IN_PROGRESS, S.CANCELLED}),
    S.IN_PROGRESS: frozenset({S.COMPLETED}),
    S.COMPLETED: frozenset(),
    S.CANCELLED: frozenset(),
    S.NO_DRIVERS: frozenset(),
    S.EXPIRED: frozenset(),
}

PASSENGER_CANCELLABLE = frozenset({S.SEARCHING, S.OFFERED, S.ACCEPTED, S.ARRIVED})
DRIVER_CANCELLABLE = frozenset({S.ACCEPTED, S.ARRIVED})
TERMINAL_STATUSES = frozenset(status for status, targets in ALLOWED_TRANSITIONS.items() if not targets)

_INVALID_MESSAGES = {
    S.ARRIVED: "Avval buyurtmani qabul qiling.",
    S.IN_PROGRESS: "Safarni boshlashdan oldin «Yetib keldim» tugmasini bosing.",
    S.COMPLETED: "Faqat boshlangan safarni yakunlash mumkin.",
    S.CANCELLED: "Bu bosqichda buyurtmani bekor qilib bo'lmaydi.",
}


def can_transition(current: RideStatus, target: RideStatus) -> bool:
    return target in ALLOWED_TRANSITIONS[current]


def ensure_transition(current: RideStatus, target: RideStatus) -> None:
    if not can_transition(current, target):
        raise ConflictError(
            _INVALID_MESSAGES.get(target, "Buyurtma holatini bunday o'zgartirib bo'lmaydi."),
            code="invalid_ride_transition",
            details={"from": current.value, "to": target.value},
        )
