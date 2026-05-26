# Django Models — Reasoning Patterns

## Understanding a model's full schema

1. `get_model_fields(ModelName)` — all fields and relationships
2. Check `relationships` for ForeignKey/M2M — these are JOIN points
3. Check `meta_options.db_table` if a custom table name exists
4. `find_model_exposure(ModelName)` — which endpoints expose this model

## Tracing a ForeignKey chain

`get_model_fields` returns each ForeignKey's `to_model`.
Call `get_model_fields` recursively on each related model to build the chain.
Stop at 3 levels — deeper chains are usually application logic, not schema.

## Checking what's writable via API

1. `get_endpoint_payload("/api/path/")` — get the serializer
2. `get_serializer_fields(SerializerName)` — check each field's `write_only`, `read_only`
3. Fields not in `Meta.fields` cannot be written even if they exist on the model

## Abstract models

Check `bases` in `get_model_fields` result.
If a base contains "Abstract", the model inherits fields from it.
Abstract model fields are not returned — you need `get_model_fields(AbstractBaseName)` separately.
