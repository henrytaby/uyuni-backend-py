"""Explicit tenant-scope classification for every database table.

This registry is the single source of truth that Etapa 2 (ORM hooks + RLS)
will consume. It documents, for each of the 23 pre-SaaS tables and the 4 new
SaaS tables, whether the table is:

* ``global``: no ``tenant_id`` column (shared platform metadata).
* ``hybrid``: ``tenant_id`` is nullable; ``NULL`` means a platform/system row.
* ``tenant``: strictly scoped, ``tenant_id`` is ``NOT NULL``.

Keeping this explicit (instead of inferring it) makes the classification
auditable and prevents accidentally forgetting a table during the migration.
"""

from enum import Enum


class TableScope(str, Enum):
    GLOBAL = "global"
    HYBRID = "hybrid"
    TENANT = "tenant"


# --- 3 global tables (no tenant_id) -----------------------------------------
GLOBAL_TABLES: frozenset[str] = frozenset(
    {
        "user",
        "module_group",
        "module",
        # New SaaS tables (global scope)
        "plan",
        "tenant",
    }
)

# --- 4 hybrid tables (tenant_id nullable) -----------------------------------
HYBRID_TABLES: frozenset[str] = frozenset(
    {
        "role",
        "role_module",
        "audit_log",
        "user_log_login",
    }
)

# --- 16 strictly tenant-scoped tables (tenant_id NOT NULL) ------------------
TENANT_SCOPED_TABLES: frozenset[str] = frozenset(
    {
        "user_role",
        "user_revoked_token",
        "pending_asset_deletion",
        "task",
        # 12 commerce_* tables
        "commerce_category",
        "commerce_channel",
        "commerce_storage_location",
        "commerce_investment_round",
        "commerce_batch",
        "commerce_product_master",
        "commerce_product_master_image",
        "commerce_product_master_external_link",
        "commerce_product",
        "commerce_sale_number_sequence",
        "commerce_sale",
        "commerce_sale_item",
        # New SaaS tables (strict tenant scope)
        "tenant_user",
        "tenant_invitation",
    }
)

#: The exact 23 pre-SaaS tables. Kept separate for count-based validation.
EXISTING_TABLES: frozenset[str] = (
    (GLOBAL_TABLES - {"plan", "tenant"})
    | HYBRID_TABLES
    | (TENANT_SCOPED_TABLES - {"tenant_user", "tenant_invitation"})
)

ALL_TABLES: frozenset[str] = GLOBAL_TABLES | HYBRID_TABLES | TENANT_SCOPED_TABLES

_SCOPE_BY_TABLE: dict[str, TableScope] = {
    **{name: TableScope.GLOBAL for name in GLOBAL_TABLES},
    **{name: TableScope.HYBRID for name in HYBRID_TABLES},
    **{name: TableScope.TENANT for name in TENANT_SCOPED_TABLES},
}


def get_table_scope(table_name: str) -> TableScope:
    """Return the tenant scope of ``table_name``.

    Raises:
        KeyError: when the table is not classified (fail-closed).
    """

    try:
        return _SCOPE_BY_TABLE[table_name]
    except KeyError:
        raise KeyError(
            f"Table '{table_name}' is not classified in the tenancy registry"
        ) from None


def is_tenant_scoped(table_name: str) -> bool:
    """Return ``True`` only for strictly tenant-scoped tables."""

    return _SCOPE_BY_TABLE.get(table_name) is TableScope.TENANT


def validate_registry() -> None:
    """Validate the classification is complete, disjoint and correctly sized.

    Raises:
        AssertionError: when the registry invariants do not hold.
    """

    assert len(EXISTING_TABLES) == 23, (
        f"Expected 23 existing tables, found {len(EXISTING_TABLES)}"
    )
    assert len(HYBRID_TABLES) == 4, "Expected exactly 4 hybrid tables"
    assert len(TENANT_SCOPED_TABLES) - 2 == 16, (
        "Expected exactly 16 existing tenant-scoped tables"
    )
    assert len(GLOBAL_TABLES) - 2 == 3, "Expected exactly 3 existing global tables"
    assert not (GLOBAL_TABLES & HYBRID_TABLES), "global/hybrid scopes overlap"
    assert not (GLOBAL_TABLES & TENANT_SCOPED_TABLES), "global/tenant scopes overlap"
    assert not (HYBRID_TABLES & TENANT_SCOPED_TABLES), "hybrid/tenant scopes overlap"
    assert len(_SCOPE_BY_TABLE) == len(ALL_TABLES), "duplicate table classification"


validate_registry()
