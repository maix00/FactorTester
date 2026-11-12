"""Custom factor blueprint assembly."""

from flask import Blueprint

factor_library_internal_bp = Blueprint(
    'factor_library_internal', __name__,
    url_prefix='/api/internal/factor-library',
)

# User-facing route used by the React editor; Manager forwards it to the same
# handler on the internal blueprint.
factor_library_public_bp = Blueprint('factor_library_public', __name__)

def register_routes() -> None:
    from server.modules.custom_factors import (  # noqa: F401
        catalog_routes,
        crud_routes,
        editor_routes,
        factor_library_routes,
        formula_preview,
        source_sync_routes,
    )
