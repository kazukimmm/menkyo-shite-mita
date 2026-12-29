# packages/contracts — API の形の正本

- `openapi.yaml` が API の形の正本。API を変えるときは **まずここを変える**。
- `make gen-types`（= `make generate` = `npm run generate`）で画面側の型 `apps/web/src/api/schema.gen.ts` を作り直す。
- `make lint` は生成物が古いと失敗する。`make test` は API の実装が契約と合わないと失敗する（`services/api/tests/test_contract.py`）。
