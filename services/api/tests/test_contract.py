"""API の実装が packages/contracts/openapi.yaml（正本）と一致しているかを確かめる。

1. FastAPI が出す定義（app.openapi()）と正本を比べる：
   パス・operationId・問い合わせの項目・状態コード・応答の型の名前、
   型ごとの項目・必須・列挙・上限下限・null を許すか。
2. 実際の応答を、正本の JSON Schema で検査する（3つのサンプル住所・エラーも）。
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from rehearsal.domain.rehearsal import (
    MAX_ERRANDS,
    MAX_STAY_MINUTES,
    MAX_TIMES_PER_WEEK,
    MAX_WALK_METERS,
)
from rehearsal.main import create_app
from rehearsal.settings import Settings, find_repo_root
from rehearsal_pipeline.expected import sample_request
from rehearsal_pipeline.fixtures.spec import SAMPLE_REQUESTS, SampleRequest

MakeSettings = Callable[..., Settings]

HTTP_METHODS = {"get", "post", "put", "patch", "delete"}
# 比べる制約（説明・既定値・タイトルは比べない）
LIMIT_KEYS = (
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "minItems",
    "maxItems",
    "minLength",
    "maxLength",
    "pattern",
    "format",
)


def _contract() -> dict[str, Any]:
    path = find_repo_root() / "packages" / "contracts" / "openapi.yaml"
    with path.open(encoding="utf-8") as f:
        data: dict[str, Any] = yaml.safe_load(f)
    return data


@pytest.fixture(scope="module")
def contract() -> dict[str, Any]:
    return _contract()


@pytest.fixture
def app(make_settings: MakeSettings) -> FastAPI:
    return create_app(make_settings())


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


# --- 定義の比べ方 ---


def _ref_name(ref: str) -> str:
    return ref.rsplit("/", 1)[-1]


def normalize(schema: Any) -> Any:
    """書き方の違い（anyOf と oneOf、型の並び、null の書き方、タプル）をならした形にする。"""
    if isinstance(schema, bool):
        return schema
    if "$ref" in schema:
        return {"ref": _ref_name(schema["$ref"]), "nullable": False}
    branches = schema.get("anyOf") or schema.get("oneOf")
    if branches:
        non_null = [b for b in branches if b.get("type") != "null"]
        nullable = len(non_null) < len(branches)
        if all(set(b) == {"type"} and isinstance(b["type"], str) for b in non_null):
            merged = normalize({"type": sorted(b["type"] for b in non_null)})
        elif len(non_null) == 1:
            merged = normalize(non_null[0])
        else:
            merged = {"anyOf": [normalize(b) for b in non_null], "nullable": False}
        merged["nullable"] = merged["nullable"] or nullable
        return merged

    out: dict[str, Any] = {"nullable": False}
    types = schema.get("type")
    if isinstance(types, list):
        out["nullable"] = "null" in types
        types = sorted(t for t in types if t != "null")
        types = types[0] if len(types) == 1 else types
    if types is not None:
        out["type"] = types
    if "enum" in schema:
        out["enum"] = sorted(schema["enum"])
    elif "const" in schema:
        out["enum"] = [schema["const"]]
    for key in LIMIT_KEYS:
        if key in schema:
            out[key] = schema[key]
    items = schema.get("items")
    prefix = schema.get("prefixItems")
    if prefix and all(p == prefix[0] for p in prefix):
        items = prefix[0]
    if items is not None:
        out["items"] = normalize(items)
    if "properties" in schema:
        out["properties"] = {k: normalize(v) for k, v in schema["properties"].items()}
        out["required"] = sorted(schema.get("required", []))
    elif "additionalProperties" in schema:
        out["additionalProperties"] = normalize(schema["additionalProperties"])
    if "propertyNames" in schema:
        out["propertyNames"] = normalize(schema["propertyNames"])
    return out


def _operations(spec: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    return {
        (path, method): op
        for path, item in spec["paths"].items()
        for method, op in item.items()
        if method in HTTP_METHODS
    }


def _response_refs(op: dict[str, Any], spec: dict[str, Any]) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for code, response in op["responses"].items():
        if "$ref" in response:
            response = spec["components"]["responses"][_ref_name(response["$ref"])]
        schema = response.get("content", {}).get("application/json", {}).get("schema", {})
        out[str(code)] = _ref_name(schema["$ref"]) if "$ref" in schema else None
    return out


def _params(op: dict[str, Any]) -> dict[tuple[str, str], tuple[bool, Any]]:
    params = {}
    for p in op.get("parameters", []):
        schema = normalize(p["schema"])
        schema["nullable"] = False  # 省略できる問い合わせの項目は null の書き方が揺れるので比べない
        params[(p["name"], p["in"])] = (p.get("required", False), schema)
    return params


def _body_ref(op: dict[str, Any]) -> str | None:
    body = op.get("requestBody")
    if body is None:
        return None
    return _ref_name(body["content"]["application/json"]["schema"]["$ref"])


# --- 定義が一致するか ---


def test_paths_and_operation_ids_match_contract(app: FastAPI, contract: dict[str, Any]) -> None:
    implemented = {k: op["operationId"] for k, op in _operations(app.openapi()).items()}
    expected = {k: op["operationId"] for k, op in _operations(contract).items()}
    assert implemented == expected


def test_parameters_bodies_and_responses_match_contract(
    app: FastAPI, contract: dict[str, Any]
) -> None:
    implemented = app.openapi()
    impl_ops = _operations(implemented)
    for key, op in _operations(contract).items():
        impl = impl_ops[key]
        assert _params(impl) == _params(op), key
        assert _body_ref(impl) == _body_ref(op), key
        assert _response_refs(impl, implemented) == _response_refs(op, contract), key


def test_schemas_match_contract(app: FastAPI, contract: dict[str, Any]) -> None:
    implemented = app.openapi()["components"]["schemas"]
    expected = contract["components"]["schemas"]
    assert set(implemented) == set(expected)
    for name, schema in expected.items():
        assert normalize(implemented[name]) == normalize(schema), name


def test_normalize_catches_a_changed_limit(contract: dict[str, Any]) -> None:
    walk = contract["components"]["schemas"]["WalkPreference"]
    changed = {
        **walk,
        "properties": {**walk["properties"], "max_meters": {"type": "number", "maximum": 1}},
    }
    assert normalize(changed) != normalize(walk)


def test_contract_limits_match_the_domain(contract: dict[str, Any]) -> None:
    schemas = contract["components"]["schemas"]
    assert schemas["RehearsalRequest"]["properties"]["errands"]["maxItems"] == MAX_ERRANDS
    assert schemas["Errand"]["properties"]["times_per_week"]["maximum"] == MAX_TIMES_PER_WEEK
    stay = schemas["Errand"]["properties"]["stay_minutes"]["oneOf"][0]
    assert stay["maximum"] == MAX_STAY_MINUTES
    assert schemas["WalkPreference"]["properties"]["max_meters"]["maximum"] == MAX_WALK_METERS


def test_docs_list_every_endpoint(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200
    paths = client.get("/openapi.json").json()["paths"]
    expected = {"/geocode", "/places", "/rehearsal", "/support", "/health"}
    assert expected <= set(paths)


# --- 実際の応答が正本の形か ---


def _errors(contract: dict[str, Any], schema_name: str, body: Any) -> list[str]:
    root = {**contract, "$ref": f"#/components/schemas/{schema_name}"}
    validator = Draft202012Validator(root)
    return [f"{list(e.path)}: {e.message}" for e in validator.iter_errors(body)]


def test_health_response_matches_contract_schema(
    make_settings: MakeSettings, contract: dict[str, Any]
) -> None:
    cases = [
        make_settings(),
        make_settings(routing_engine="otp", data_mode="real", odpt_api_key="x"),
    ]
    for settings in cases:
        with TestClient(create_app(settings)) as client:
            body = client.get("/health").json()
        assert _errors(contract, "HealthResponse", body) == []


def test_lookup_responses_match_contract_schema(
    client: TestClient, contract: dict[str, Any]
) -> None:
    geocode = client.get("/geocode", params={"q": "SAMPLE"}).json()
    assert geocode["candidates"]
    assert _errors(contract, "GeocodeResponse", geocode) == []

    home = geocode["candidates"][0]
    places = client.get("/places", params={"lat": home["lat"], "lon": home["lon"]}).json()
    assert places["places"]
    assert _errors(contract, "PlacesResponse", places) == []

    code = places["places"][0]["municipality_code"]
    support = client.get("/support", params={"municipality_code": code}).json()
    assert _errors(contract, "SupportResponse", support) == []


@pytest.mark.parametrize("sample", SAMPLE_REQUESTS, ids=lambda s: s.home_id)
def test_rehearsal_response_matches_contract_schema(
    client: TestClient, contract: dict[str, Any], sample: SampleRequest
) -> None:
    body = sample_request(sample).model_dump(mode="json")
    assert _errors(contract, "RehearsalRequest", body) == []
    response = client.post("/rehearsal", json=body)
    assert response.status_code == 200
    assert _errors(contract, "RehearsalResponse", response.json()) == []


def test_error_responses_match_contract_schema(
    client: TestClient, contract: dict[str, Any]
) -> None:
    bad = [
        client.get("/geocode", params={"q": ""}),
        client.get("/places", params={"lat": 91, "lon": 0}),
        client.get("/support", params={"municipality_code": "12"}),
        client.post("/rehearsal", json={"home": {"lat": 0, "lon": 0}}),
    ]
    for response in bad:
        assert response.status_code == 422
        assert _errors(contract, "ValidationErrorResponse", response.json()) == []
