"""Resolve frozen strategies and factor expressions for planning and replay."""

from server.modules.shared.run_spec_resolution.factors import RunFactorResolver
from server.services.nautilus_bridge.strategy_families import (
    CrossSectionalGroup, ThresholdState, validate_factor_roles,
)
from .family_policy import _family_integer


def resolve_strategy_consumers(templates, *, shared, owner):
    """Resolve each immutable factor once, retaining per-strategy role bindings."""
    if not isinstance(templates, list) or not templates or any(not isinstance(x, dict) for x in templates):
        raise ValueError('strategy plan is missing')
    resolver = RunFactorResolver(
        owner=owner, frozen_factors=shared.get("factors") or [],
        external_factor_artifacts=shared.get("external_factor_artifacts"),
    )
    resolved_factors = {}
    consumers = []
    for i, template in enumerate(templates):
        kind = str(template.get('kind') or '')
        parameters = template.get('parameters') or {}
        if kind == 'cross_sectional_group':
            allocation_policy = str(parameters.get('allocation_policy') or 'equal_notional')
            family = CrossSectionalGroup(
                _family_integer(parameters.get('split_count'), 'split_count', default=0),
                _family_integer(parameters.get('group_index'), 'group_index', default=0),
                str(parameters.get('screen_rule') or 'disabled'),
                float(parameters.get('screen_lower') or 0),
                float(parameters.get('screen_upper') or 0),
                str(parameters.get('position_policy') or 'rebalance_to_target'),
                str(parameters.get('rebalance_trigger') or 'on_factor_signal'),
                allocation_policy,
                str(parameters.get('sizing_transform') or 'proportional'),
                _family_integer(
                    parameters.get('volatility_lookback'),
                    'volatility_lookback',
                    default=20,
                ),
                str(parameters.get('volatility_warmup') or 'equal_notional'),
                str(parameters.get('quantity_rounding_policy') or 'floor_to_lot'),
            )
        elif kind == 'threshold':
            family = ThresholdState(
                float(parameters.get('entry_threshold') or 0),
                float(parameters.get('exit_threshold') or 0),
                str(parameters.get('side_mode') or 'long_short'),
                str(parameters.get('quantity_rounding_policy') or 'floor_to_lot'),
                str(parameters.get('threshold_mode') or 'absolute'),
                float(parameters.get('quantile_entry', 0.8)),
                float(parameters.get('quantile_exit', 0.6)),
            )
        else:
            raise ValueError(f'unsupported strategy family: {kind}')
        roles = template.get("factor_roles")
        validate_factor_roles(kind, roles)
        bindings = {}
        factor_refs = {}
        for role, binding in roles.items():
            if not isinstance(binding, dict):
                raise ValueError(f'factor role {role!r} has an invalid binding')
            ref = str(binding.get('ref') or '')
            if not ref.startswith('factor:v2:'):
                raise ValueError(f'factor role {role!r} must freeze its immutable ref')
            if ref not in resolved_factors:
                factor = resolver.resolve(factor_ref=ref, alias=str(binding.get('alias') or ''))
                expression = getattr(factor, 'expr', None)
                if expression is None:
                    raise ValueError(f'factor role {role!r} has no FactorExpr')
                resolved_factors[ref] = expression
            bindings[str(role)] = resolved_factors[ref]
            factor_refs[str(role)] = ref
        consumers.append({
            "strategy_id": str(template.get("strategy_id") or f"FactorFamily-{i:03}"),
            "family": family, "factor_bindings": bindings, "factor_refs": factor_refs,
            "products": template.get("products") or None,
            "margin_target_ratio": parameters.get("margin_target_ratio"),
        })
    return consumers
