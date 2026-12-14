"""Size bounds are removed from a schema without touching anything that is only a name."""

from meridian.models.adapters.openai_compat import without_limits


def test_bounds_go_and_names_stay() -> None:
    schema = {
        "type": "object",
        "required": ["format"],
        "properties": {
            "format": {"type": "string", "maxLength": 5, "enum": ["a", "b"]},
            "items": {"type": "array", "maxItems": 100, "items": {"$ref": "#/$defs/pattern"}},
        },
        "$defs": {"pattern": {"type": "string", "pattern": "x", "minLength": 1}},
    }
    assert without_limits(schema) == {
        "type": "object",
        "required": ["format"],
        "properties": {
            "format": {"type": "string", "enum": ["a", "b"]},
            "items": {"type": "array", "items": {"$ref": "#/$defs/pattern"}},
        },
        "$defs": {"pattern": {"type": "string"}},
    }
    assert schema["properties"]["format"]["maxLength"] == 5  # the original is not changed
