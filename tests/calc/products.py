"""Load a real local product only when a manual audit explicitly requests it."""
from __future__ import annotations


def load_local_product(name):
    from sources.LocalCNFutures.CNFutures import CNFutures

    return CNFutures(name)
