"""Project the native Venue contract into the editable workspace schema."""

from server.services.nautilus_bridge.native_configuration import native_configuration_schema
from tools.testers.settings.json_schema import configuration_editor_contract


def _field_schema(field: dict, *, english: bool) -> dict:
    kind = field["type"]
    title = field["path"].replace("_", " ").capitalize() if english else field["label"]
    decimal = {"type": ["string", "number"]}
    if kind == "enum":
        value = {"oneOf": [
            {"const": item["value"], "title": item["value"] if english else item["label"]}
            if isinstance(item, dict) else {"const": item, "title": item}
            for item in field["options"]
        ]}
        # Earlier saved drafts can still inherit their explicit global fee model.
        if field["path"] == "fee_model.type":
            value["oneOf"].append({"const": "inherit", "title": "Inherit" if english else "继承"})
    elif kind in {"integer", "number", "boolean"}:
        value = {"type": kind}
    elif kind in {"integer_array", "money_array"}:
        item = {"type": "integer" if kind == "integer_array" else "string"}
        item.update({key: field[key] for key in ("minimum", "maximum") if key in field})
        value = {"type": "array", "items": item}
        if "length" in field:
            value.update(minItems=field["length"], maxItems=field["length"])
    elif kind in {"decimal_map", "rate_map"}:
        item = decimal if kind == "decimal_map" else {
            "type": "array", "items": decimal, "minItems": 2, "maxItems": 2,
        }
        value = {"type": "object", "additionalProperties": item}
    elif kind == "decimal":
        value = decimal
    else:
        value = {"type": "string"}
    if kind in {"number", "integer"}:
        value.update({key: field[key] for key in ("minimum", "maximum") if key in field})
    if field.get("nullable"):
        value = {"anyOf": [value, {"type": "null"}]}
    value["title"] = title
    if "default" in field:
        value["x-venue-default"] = field["default"]
    if field.get("editable") is False:
        value["readOnly"] = True
    return value


def backtest_editor_contract(*, locale: str) -> dict:
    editor = configuration_editor_contract(locale=locale)
    native = native_configuration_schema()
    english = locale.startswith("en")
    native_properties: dict = {}
    fields = []
    for field in native["fields"]:
        path = field["path"].split(".")
        target = native_properties
        for part in path[:-1]:
            target = target.setdefault(part, {"type": "object", "properties": {}})["properties"]
        target[path[-1]] = _field_schema(field, english=english)
        fields.append({"path": path, "section": field["section"], "visible_if": field.get("visible_if") or {}})
    basics = {
        item["path"]: _field_schema(item, english=english)
        for item in [native["venue_identity"], *native["venue_fields"]]
    }
    item_schema = {
        "type": "object",
        "properties": {**basics, "native_config": {"type": "object", "properties": native_properties}},
    }
    bindings = {
        "type": "array",
        "items": {"type": "object", "properties": {
            "strategy_id": {"type": "string"},
            "venue_ids": {"type": "array", "uniqueItems": True, "items": {"type": "string"}},
        }},
    }
    backtest = editor["schema"]["properties"]["analyses"]["properties"]["backtest"]["properties"]
    settings = backtest["execution"]["properties"]["settings"]["properties"]
    settings["venues"]["items"] = item_schema
    settings["strategy_venue_bindings"] = bindings
    settings["historical_fee_schedules"] = {
        "type": "object",
        "title": "Historical fee schedules" if english else "历史费率表",
        "additionalProperties": {"type": "object", "additionalProperties": {"type": "array"}},
    }
    settings["historical_margin_schedules"] = {
        "type": "object",
        "title": "Historical margin schedules" if english else "历史保证金表",
        "description": (
            "Use strings for the effective Unix nanoseconds, initial margin ratio and maintenance margin ratio in each row."
            if english else "每行依次用字符串填写生效时间（Unix 纳秒）、初始保证金比例、维持保证金比例。"
        ),
        "additionalProperties": {"type": "array"},
    }
    # Historical drafts can contain a decimal as text, and currencies beyond the
    # earlier editor's single suggestion. Venue freezing still validates both.
    for key, types in (("initial_capital_major", ["number", "string"]), ("base_currency", "string")):
        settings[key] = {"type": types, "title": settings[key]["title"]}
    # Older drafts place these values directly on the analysis. They remain
    # editable in their existing location until submitted and frozen.
    backtest.update(venues=settings["venues"], strategy_venue_bindings=bindings)
    editor["catalog"] = [
        row for row in editor["catalog"]
        if row["analysis"] != "backtest" or row["key"] not in {"initial_capital_major", "base_currency"}
    ]
    editor["venue_editor"] = {
        "fields": fields,
        "sections": [{"id": row["id"], "label": row["id"].capitalize() if english else row["label"]} for row in native["sections"]],
    }
    return editor
