"""Typed view references for alternate series of one classified product."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ProductSeriesRef:
    """A logical product backed by one explicitly selected price series.

    A continuous-series reference is a product identity in selection and
    RunSpec inputs, even though it shares source files and physical contracts
    with its parent product. ``selectable_product`` keeps ordinary chart-only
    price variants out of product-group membership.
    """

    product: Any
    variant: str
    label: str
    backing_product_name: str
    adjusted: bool = False
    selectable_product: bool = False
    source_member_id: str = ""

    @property
    def key(self) -> str:
        return self.name

    @property
    def name(self) -> str:
        return f"{getattr(self.product, 'name', self.product)}::{self.variant}"

    @property
    def alias(self) -> str:
        """Alias used only to locate the source-owned backing file."""
        alias = str(getattr(self.product, "alias", self.backing_product_name))
        if self.variant.startswith("secondary_"):
            return alias.replace(".", "_S.", 1)
        return alias

    @property
    def code(self) -> str:
        return str(getattr(self.product, "code", ""))

    @property
    def exchange_id(self) -> str:
        return str(getattr(self.product, "exchange_id", ""))

    @property
    def display_name(self) -> str:
        parent = str(getattr(self.product, "desc", "") or getattr(self.product, "name", ""))
        return f"{parent} · {self.label}" if parent else self.label

    @property
    def timezone(self) -> str | None:
        return getattr(self.product, "timezone", None)

    @property
    def _is_cn_futures_main_product(self) -> bool:
        return bool(getattr(self.product, "_is_cn_futures_main_product", False))

    @property
    def product_ref(self) -> str:
        from tools.products.classifier_paths import classifier_series_path

        return classifier_series_path(self)

    def __str__(self) -> str:
        return self.name
