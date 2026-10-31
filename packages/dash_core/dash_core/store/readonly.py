"""Vista de solo lectura del almacén para plugins con `permissions.store: read`."""

from typing import Any

# Métodos que escriben o tocan credenciales: prohibidos en la vista
_WRITE_PREFIXES = ("add_", "upsert_", "update_", "delete_", "put_", "start_", "finish_", "prune", "revoke_",
                   "touch_", "kv_set", "supersede_", "import_")
# export_rows recorre kv y api_keys (hash de la contraseña, secreto de sesión): no es para plugins
_SECRET_METHODS = {"find_api_key", "list_api_keys", "kv_get", "close", "export_rows"}


class ReadOnlyStore:
    def __init__(self, store: Any) -> None:
        object.__setattr__(self, "_store", store)

    def __getattr__(self, name: str) -> Any:
        if name.startswith(_WRITE_PREFIXES) or name in _SECRET_METHODS:
            raise PermissionError(f"El plugin solo puede leer el almacén: {name}() no está permitido")
        return getattr(self._store, name)

    def __setattr__(self, name: str, value: Any) -> None:
        raise PermissionError("La vista del almacén es de solo lectura")

    @property
    def backend(self) -> str:
        return self._store.backend
