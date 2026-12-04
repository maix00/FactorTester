"""Versioned screening-only family, using the ordinary strategy form contract."""

from copy import deepcopy
import math

REF = "research-screening:source-pools"
REVISION = REF + ":revision:1"
COMPONENTS = {
    "classify": ["source-comparison-window.v1"],
    "enter": [
        "conditional-current-proxy.v1+direct.v1",
        "conditional-current-proxy.v1+no-empirical-rejection.v1",
    ],
    "exit": ["visible-effective-disqualification.v1"],
    "observe": ["operational-events.v1", "data-only.v1"],
    "recover": ["explicit-resolution-and-membership.v1"],
    "rank": ["relative.v1", "drawdown.v1"],
}
FIELDS = [
    {
        "key": "source_snapshot_ref",
        "label": "来源冻结快照引用",
        "type": "string",
        "required": True,
    },
    {
        "key": "decision_at",
        "label": "决策时点（含时区）",
        "type": "string",
        "required": True,
    },
    *[
        {
            "key": k + "__revision",
            "label": {
                "classify": "分类",
                "enter": "入池",
                "exit": "出池",
                "observe": "观察",
                "recover": "恢复",
                "rank": "排名",
            }[k]
            + "组件版本",
            "section": {
                "classify": "分类",
                "enter": "入池",
                "exit": "出池",
                "observe": "观察",
                "recover": "恢复",
                "rank": "排名",
            }[k],
            "type": "enum",
            "values": v,
            "default": v[0],
            "required": True,
        }
        for k, v in COMPONENTS.items()
    ],
    {
        "key": "capacity__formula",
        "label": "研究容量公式",
        "section": "研究容量",
        "type": "enum",
        "values": ["ceil_fraction", "ceil_sqrt"],
        "default": "ceil_fraction",
        "required": True,
    },
    {
        "key": "capacity__fraction",
        "label": "分组研究容量比例（非实盘配置）",
        "section": "研究容量",
        "type": "number",
        "minimum": 0.000001,
        "maximum": 1,
        "default": 0.5,
        "required": True,
    },
]
_TEMPLATE = dict(
    strategy_ref=REF,
    template_ref=REF,
    revision_ref=REVISION,
    strategy_revision_ref=REVISION,
    family_ref="research-screening-family:source-pools",
    family_revision_ref="research-screening-family:source-pools:revision:1",
    name="研究池筛选（不发订单）",
    library_scope="public",
    read_only=True,
    execution="screening_only",
    binding_path=["analyses", "screening", "strategy_bindings"],
    configuration_schema={
        "schema_ref": REF + ":schema:1",
        "version": 1,
        "fields": FIELDS,
    },
)
# Exact revisions are authoritative; changing catalog defaults never rewrites them.
_BY_REVISION = {REVISION: deepcopy(_TEMPLATE)}


def screening_catalog():
    return {
        "items": [deepcopy(_TEMPLATE)],
        "families": [
            {
                "family_ref": _TEMPLATE["family_ref"],
                "family_revision_ref": _TEMPLATE["family_revision_ref"],
                "name": _TEMPLATE["name"],
                "configuration_schema": deepcopy(_TEMPLATE["configuration_schema"]),
            }
        ],
    }


def normalize_binding(raw):
    if not isinstance(raw, dict):
        raise ValueError("screening binding must be an object")
    if set(raw) - {
        "binding_id",
        "strategy_id",
        "template_ref",
        "revision_ref",
        "parameters",
    }:
        raise ValueError(
            "unknown screening binding fields; no factor/order binding permitted"
        )
    if raw.get("template_ref") != REF or raw.get("revision_ref") not in _BY_REVISION:
        raise ValueError("unknown exact screening implementation revision")
    template = _BY_REVISION[raw["revision_ref"]]
    params = raw.get("parameters")
    if not isinstance(params, dict):
        raise ValueError("screening parameters must be an object")
    specs = {s["key"]: s for s in template["configuration_schema"]["fields"]}
    if set(params) - set(specs):
        raise ValueError(
            "unknown/cross-component screening parameters: "
            + ",".join(sorted(set(params) - set(specs)))
        )
    result = {}
    for key, spec in specs.items():
        v = params.get(key, spec.get("default"))
        if spec["type"] == "number":
            if (
                isinstance(v, bool)
                or not isinstance(v, (int, float))
                or not math.isfinite(v)
                or not spec["minimum"] <= v <= spec["maximum"]
            ):
                raise ValueError("invalid " + key)
        elif (
            not isinstance(v, str)
            or not v.strip()
            or len(v) > 256
            or any(ord(c) < 32 for c in v)
        ):
            raise ValueError("invalid " + key)
        if spec.get("values") and v not in spec["values"]:
            raise ValueError("invalid component value " + key)
        result[key] = v
    for key in ["strategy_id", "binding_id"]:
        v = raw.get(key)
        if (
            not isinstance(v, str)
            or not v.strip()
            or len(v) > 256
            or any(ord(c) < 32 for c in v)
        ):
            raise ValueError("invalid " + key)
    return dict(
        binding_id=raw["binding_id"],
        strategy_id=raw["strategy_id"],
        template_ref=REF,
        revision_ref=raw["revision_ref"],
        family_revision_ref=template["family_revision_ref"],
        schema_ref=template["configuration_schema"]["schema_ref"],
        parameters=result,
        strategy_kind="screening_only",
        execution="screening_only",
        components={k: result[k + "__revision"] for k in COMPONENTS},
    )


def screening_template(template_ref, revision_ref=None):
    """Use the same frozen revision lookup contract as other built-in templates."""
    from copy import deepcopy
    if template_ref != REF:
        return None
    value = _BY_REVISION.get(revision_ref or REVISION)
    return deepcopy(value) if value is not None else None
