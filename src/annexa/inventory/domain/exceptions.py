from annexa.shared.domain.exceptions import ConflictError


class InvalidStateTransitionError(ConflictError):
    code = "INVALID_STATE_TRANSITION"
    title = "Invalid state transition"

    def __init__(self, current_state: str, target_state: str) -> None:
        super().__init__(f"Cannot transition AI system from '{current_state}' to '{target_state}'.")


class SystemNameTakenError(ConflictError):
    code = "SYSTEM_NAME_TAKEN"
    title = "System name already in use"

    def __init__(self, name: str) -> None:
        super().__init__(f"An AI system named '{name}' already exists.")


class StaleSystemVersionError(ConflictError):
    code = "STALE_VERSION"
    title = "System was modified concurrently"

    def __init__(self) -> None:
        super().__init__("The AI system changed since it was read. Reload and retry.")
