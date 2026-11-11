"""State owned by a page- or run-scoped factor-evaluation session."""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    from server.identity.principal import Principal
    from tools.data.types import DataTime
    from tools.factors.Factors import Factor
    from tools.factors.FactorRunResult import FactorRunResult
    from tools.products.Product import Product


class FactorTesterState:
    def __init__(
        self,
        products,
        alias: Optional[str] = None,
        start_dt: Optional["DataTime"] = None,
        end_dt: Optional["DataTime"] = None,
        user: Optional["Principal"] = None,
    ) -> None:
        self.alias = alias
        self.user = user
        self.products: set["Product"] = set(products)
        self.selected_paths: list = []
        self.factors: list["Factor"] = []
        self.results: dict["Factor", "FactorRunResult"] = {}
        self._results_lock = threading.RLock()

        self.start_dt: Optional["DataTime"] = None
        self.end_dt: Optional["DataTime"] = None
        self.start_date: Any = None
        self.end_date: Any = None
        if start_dt is not None and end_dt is not None:
            self.start_dt = start_dt
            self.end_dt = end_dt
            self.start_date = start_dt.ts
            self.end_date = end_dt.ts

        # Product-path-selection metadata, set post-construction by
        # factor_tester_runtime.create_factor_tester_for_run -- not used by
        # the constructor itself, just declared here so attribute access
        # never falls through to AttributeError.
        self.label = ""
        self.product_group = ""
        self.product_group_template_id = ""
        self.selection_source_type = ""
        self.selection_source_key = ""
        self.product_selection = None
        self._page_uuid = None

        logging.getLogger("traderesearch.factor_evaluation").info(
            "factor_tester_initialized",
            extra={"tester_alias": self.alias, "product_count": len(self.products)},
        )
