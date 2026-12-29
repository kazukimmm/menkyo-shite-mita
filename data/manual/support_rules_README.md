# support_rules.csv の説明

高知県警察「運転免許証の自主返納支援」協賛店一覧（令和8年7月1日現在）のうち、
「1 移動支援」と「運転経歴証明書の申請手数料補助」を、計算に使える形に書き起こした表です。

- 出典1（移動支援）: https://www.police.pref.kochi.lg.jp/docs/2023103100048/file_contents/file_202679410059_1.pdf
- 出典2（手数料補助）: https://www.police.pref.kochi.lg.jp/docs/2023103100048/file_contents/file_202679410136_1.pdf
- 文字コード: UTF-8（BOM付き。Excelでそのまま開ける）

## 列

| 列 | 意味 |
| --- | --- |
| support_id | 支援のID（英数字） |
| municipality_code | 住んでいる市町村の制限があるときはその市町村コード（5桁）。住居地の制限がない支援は 39000（高知県全域） |
| area_label | 一覧に書かれている地域 |
| provider | 実施主体 |
| modes | 対象の乗り物（tram / bus / community_bus / demand / taxi / rail / none）。複数は `|` 区切り |
| service_names | 路線名・券の名前など |
| gtfs_agency_ids | GTFSの agency_id。取り込んだ時刻表にある事業者だけ入れた（5件）。空欄の支援はバス・電車の費用に効かない |
| applies_in_municipalities | その支援が**使える**市町村コード（`\|` 区切り）。住んでいる場所の条件（municipality_code）とは別。area_label から作り、「要確認」「ほか」・市町村名が無いものは空欄（6件）。空欄の支援はタクシーの費用に効かない |
| type | percent_off（割引）/ half_fare（半額）/ full_exemption（全額免除）/ pass_discount（定期の割引）/ special_fare（特別な乗車券）/ annual_voucher（毎年の利用券）/ one_time_voucher（1回だけの券・補助）/ ticket（枚数制のチケット）/ fee_subsidy（手数料補助。移動費には入れない）/ unknown |
| value_min, value_max | 割引率（%）または金額（円）。幅があるときは最小と最大 |
| value_unit | percent / yen / yen_per_year |
| min_age | 年齢条件（空欄は制限なし、または不明） |
| residence_required | 住居地の制限があるか |
| documents | 必要な書類 |
| how_to_apply | 申請・利用の方法（「返す前にやること」に表示） |
| limits | 回数・期間などの制限 |
| source_url, as_of | 出典と時点 |
| needs_review | true のときは、一覧の表の崩れなどで中身を確定できていない。**原本のPDFか事業者・役場に確認してから false にする** |
| review_note | 何を確認すべきか |

## まだやること

1. needs_review=true の行（22行）を原本のPDFで確認する。デモ地域に影響するものは `make review-support` に出る4行
2. gtfs_agency_ids が空の行：時刻表（GTFS）が手に入ったら `make support-scope` で候補を見て埋める
3. 一覧の「2 移動支援以外」「3 生活支援」は移動費に関係しないため入れていない。必要なら別の表にする
4. 最新版が出ていないか、高知県警のサイトで確認する
