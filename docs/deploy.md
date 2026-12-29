# サーバー1台で公開する手順

メモリ 4GB の Linux サーバー（Ubuntu 24.04・x86_64）1台に、`compose.prod.yml` で proxy・api・otp を動かします。
第1候補は AWS Lightsail ですが、同じ大きさのサーバーならどこでも同じ手順です。
（使っていない AWS CDK の手順は [deploy-aws-cdk.md](deploy-aws-cdk.md)）

- 【人】＝自分でやること（契約・支払い・鍵・公開の判断）。【Claude Code】＝頼めばやること
- 例の `203.0.113.10` はサーバーの IP、`198.51.100.7` は自宅の IP、`ubuntu` はサーバーの利用者名。自分のものに読み替える
- 公開は 2027-03-15 まで止めない。**この間、データは自動で更新しない**（変えるのは手順 6 を人が行ったときだけ）

## 1. サーバーを用意する【人】

1. サーバーを契約する：Ubuntu 24.04 LTS、x86_64、メモリ 4GB、ディスク 40GB 以上、東京。
   Lightsail の 4GB は月 24 ドル（2026-12 の[料金表](https://aws.amazon.com/lightsail/pricing/)。税別）
2. 固定の IP を割り当てる（Lightsail なら Static IP。付けないと、止めて動かしたときに IP が変わる）
3. 自分の PC で SSH の鍵を作り（`ssh-keygen -t ed25519`）、**公開鍵**（`.pub`）だけをサーバーに登録する
4. 事業者の画面のファイアウォールで、80 と 443 はどこからでも、22 は自分の IP だけを許可する

## 2. サーバーを準備する

5. 【人】準備スクリプトを送って動かす（中身は [scripts/server-setup.sh](../scripts/server-setup.sh)。何度動かしてもよい）

   ```powershell
   scp scripts/server-setup.sh ubuntu@203.0.113.10:
   ```

   ```powershell
   ssh -t ubuntu@203.0.113.10 "sudo bash server-setup.sh --user ubuntu"
   ```

   Docker、ファイアウォール（80・443・22 だけ）、SSH は鍵だけ、自動セキュリティ更新、スワップ 2GB、
   置き場 `/opt/rehearsal` を用意する。22 を自分の IP だけに絞るのは、手順 4 の事業者側で行う。
   事業者側に絞る機能が無いサーバーでは `--ssh-from <自分のIP>` を付けて、サーバーの中で絞る。
6. 【人】**いまの接続を閉じずに**、別の窓から SSH で入れることを確かめる。入れたら、両方を閉じて入り直す

- 自宅の IP は変わることがある。入れなくなったら、事業者の画面で 22 を許可する IP を直す。
  Lightsail では `--ssh-from` を使わない（画面の「ブラウザで SSH」も 22 を通るので、サーバーの中で絞ると助けに入れなくなる）
- サーバーの中のファイアウォール（ufw）に触りたくないときは `--no-firewall` を付ける（事業者側で必ず 80・443・22 だけに絞る）
- 自動更新は、サーバーの再起動まではしない。再起動が必要になったら（`/var/run/reboot-required` ができる）、人が時間を選んで行う
- Docker が開けたポートは ufw を通らない。外に出すポートは `compose.prod.yml` の proxy の 80・443 だけにしてある

## 3. ドメインを用意する【人】

いまは買わずに、[sslip.io](https://sslip.io/) を使う（open-questions.md #70）。固定 IP が `203.0.113.10` なら、
`203-0-113-10.sslip.io` という名前がそのままその IP を指す。登録も DNS の設定も要らない。
サーバーの `.env` に `DOMAIN=203-0-113-10.sslip.io` と書く。

- 固定 IP を手放すと、この名前は使えなくなる。公開の終わりまで外さない
- 名前の持ち主は sslip.io の運営者。止まると開けなくなるので、死活監視で気づけるようにする

自分のドメインを使うとき：

7. ドメインを買い、DNS の A レコードにサーバーの固定 IP を書く

- 期限が公開の終わり（2027-03-15）より後であることを確かめる
- DNS は A レコードだけにする（AAAA は書かない）。IPv6 で来た人は、Docker の中継で全員が同じ IP に見え、回数制限にまとめて当たることがあるため
- HTTPS の証明書は、起動したときに自動で取る。発行は同じドメインにつき 7 日に 50 枚まで（[Let's Encrypt](https://letsencrypt.org/docs/rate-limits/)）。
  取った証明書は `caddy-data` というボリュームに残る。**`docker compose down -v` はしない**（取り直しになる）。
  計算した結果のボリューム `results-cache` は、消えても作り直せるものだけ

## 4. アプリとデータを送る

8. 【Claude Code】手元でテストを通し、アプリとデータをまとめる

   ```powershell
   make ci
   ```

   ```powershell
   git archive --format=tar.gz -o var/app.tar.gz HEAD
   ```

   ```powershell
   make otp-up REGION=kochi
   ```

   ```powershell
   make precompute-demos REGION=kochi
   ```

   ```powershell
   make release-data REGION=kochi
   ```

   `precompute-demos` は見本の住所の結果を前もって計算する（約 2 分）。計算のコード・設定・データを変えたら作り直す。
   データが違えば `release-data` が止まり、コードが違えば API がその結果を使わない（`/health` の「見本の住所の結果」に出る）。
   先に `make pipeline REGION=kochi` と `make otp-build REGION=kochi` が済んでいること。
   できるのは `var/releases-out/rehearsal-data-<地域>-<日付>.tar.gz` と `.sha256`。
9. 【人】送る（`<日付>` は実際の名前に変える）

   ```powershell
   scp var/app.tar.gz var/releases-out/rehearsal-data-kochi-<日付>.tar.gz var/releases-out/rehearsal-data-kochi-<日付>.tar.gz.sha256 ubuntu@203.0.113.10:/opt/rehearsal/
   ```

10. 【人】サーバーで展開する

    ```sh
    cd /opt/rehearsal && tar xzf app.tar.gz
    python3 scripts/data_release.py install rehearsal-data-kochi-<日付>.tar.gz
    ```

## 5. 設定して公開する

11. 【人】サーバーで `.env` を作る。**サーバーにだけ置き、GitHub には上げない**

    ```sh
    cd /opt/rehearsal && install -m 600 /dev/null .env && nano .env
    ```

    ```
    REGION=kochi
    DOMAIN=買ったドメイン（例 rehearsal.example.jp）
    CONTACT=問い合わせ先のメールアドレスか URL（画面に出る。空なら何も出ず、make e2e-prod が失敗する。応募規約24で必要なので、応募の前に必ず入れる。変えたら `--build` を付けて起動し直す）
    ```

    サーバーの CPU が 2 つでなければ `SERVER_CPUS=` も書く。

    不動産情報ライブラリや ODPT の鍵は、手元の pipeline だけが使う。サーバーには置かない。
12. 【人】起動する（初回はイメージを作るので、数分〜十数分かかる。起動のたびに、経路計算を温めるのに最長 90 秒かかる）

    ```sh
    docker compose -f compose.prod.yml up -d --build --wait
    ```

13. 【Claude Code】外から確かめる
    - `https://<ドメイン>/api/health` の `status` が `ok`、`components.routing.active` が `otp`、`region` が選んだ地域
    - 画面で、住所の入力から結果・印刷まで通る
    - `http://<サーバーのIP>:8000` と `:8080` に届かない
14. 【人】サーバーを1回再起動し（`sudo reboot`）、何もしなくても戻ることを確かめる
15. 【人】下の「死活監視」を設定する

## 6. 変えるとき・戻すとき【人】

| したいこと | サーバーで（`/opt/rehearsal`） |
|---|---|
| 新しいデータを入れる | 8〜9 のデータだけ送り、`make install-data ARCHIVE=rehearsal-data-….tar.gz` |
| **前のデータに戻す** | `make rollback-data` |
| 展開してある版を見る | `python3 scripts/data_release.py list` |
| 選んだ版にする | `python3 scripts/data_release.py use <日付> --restart` |
| アプリを新しくする | `app.tar.gz` を送って展開し、手順 12 |
| 様子を見る | `docker compose -f compose.prod.yml ps`、`… logs --tail 100 api`、`docker stats` |

- データを切り替えると、OTP がグラフを読み直すあいだ（1分ほど）計算ができない

### 自動で戻るもの・戻らないもの

| 起きたこと | どうなるか |
|---|---|
| コンテナの中のプログラムが落ちた・サーバーが再起動した | Docker が自動で戻す（`restart: unless-stopped`） |
| 動いたまま固まった（`ps` で unhealthy） | 見張り役の `healer` が自動で再起動する（下の説明） |
| 人が `docker kill`・`docker stop` で止めた | **自動では戻らない**（Docker が「人が止めた」とみなす仕様）。`docker compose -f compose.prod.yml up -d --no-build` で戻す |

- `healer` は 10 秒ごとに状態を見て、unhealthy が 3 回続いたら再起動する。api を固めて試すと、
  元に戻るまで 88 秒だった（2026-12-23、手元の Docker。Docker が unhealthy と決めるまでの時間を含む）
- systemd のタイマーではなくコンテナにしたのは、手元・GitHub・サーバーで同じものを試せて、サーバーに入れるものが増えないため。
  Docker を操作できる口（`docker.sock`）を持つので、ネットワークにつながず、外から何も届かないようにしてある
- otp が使えないと api も unhealthy になる。そのときは otp を先に直し、api には触らない
- 再起動しても直らないときは死活監視のメールが来る。`… logs --tail 100 <サービス>` を見る

### 期限が切れる時刻表を入れ替える

公開期間（2027-03-15 まで）の途中で、次の 2 件の期限が切れる（2026-12-28 時点。最新は `make data-report REGION=kochi`）。

| 時刻表 | 期限 | 地域設定の id |
|---|---|---|
| 南国市「NACOバス」 | 2027-02-20 | `nangokucity--nankokucity-bus` |
| 高知駅前観光 高速バス | 2027-03-13 | `kochi-ekimae-kanko--ekimae-expressbus` |

計算は 2027-01-18〜24 の週で固定しているので、**期限の日を過ぎてもサーバーは止まらず、結果も変わらない**。
ただし、期限後の本当の時刻とはずれることがある。入れ替えは次の順に、人が日を選んで行う。

1. [GTFS データリポジトリ](https://gtfs-data.jp) で、新しい版が出ているかを見る。出ていなければ何もしない
2. 手元で取り直して、作り直す（OTP のグラフと見本の結果も新しくなる）

   ```powershell
   uv run rehearsal-pipeline fetch-gtfs --region kochi --refresh
   ```

   ```powershell
   make pipeline REGION=kochi
   ```

   ```powershell
   make otp-build REGION=kochi
   ```

   ```powershell
   make otp-up REGION=kochi
   ```

   ```powershell
   make precompute-demos REGION=kochi
   ```

3. `make data-report REGION=kochi` で、期限と、計算に使う週を確かめる。新しい版の始まりが遅いと、使う週も後ろに動く。
   **見本の結果の金額や便も変わりうる**ので、説明の文章や写真の数字と見比べる
4. `make release-data REGION=kochi` でまとめ、手順 9 のとおりに送り、サーバーで `make install-data ARCHIVE=…` で切り替える
5. `make e2e-prod` と `make compare-prod` を通す。おかしければ、サーバーで `make rollback-data`

## 死活監視【人】

見る先は `https://<ドメイン>/api/health`。OTP が落ちていても 200 を返し、本文が `"status":"degraded"` になるので、
**本文に `"status":"ok"` があること**（キーワード監視）を条件にする。住所や IP は含まれない。

| サービス（2026-12 時点の無料プラン） | 間隔 | キーワード監視 | 注意点 |
|---|---|---|---|
| **[UptimeRobot](https://uptimerobot.com/pricing/)（おすすめ）** | 5分 | 無料で使える | 監視 50 件まで |
| [HetrixTools](https://hetrixtools.com/pricing/uptime-monitor/) | 1分 | 無料で使えるかは料金ページで確認できず | 監視 15 件まで。**90日ごとにログインが必要** |
| [Better Stack](https://betterstack.com/pricing) | 無料の間隔は料金ページで確認できず | 同左 | 監視 10 件まで。個人利用向け |

おすすめの理由：必要なキーワード監視が無料に入ると明記されている。5分の間隔で、審査の用途には足りる。

1. 登録し、次のとおりに入れる

   | 項目 | 入れる値 |
   |---|---|
   | Monitor Type | Keyword |
   | Friendly Name | 免許返納してみた |
   | URL | `https://13-114-67-29.sslip.io/api/health` |
   | Keyword | `"status":"ok"` |
   | 知らせる条件（Alert when） | キーワードが**無い**とき（not exists） |
   | Monitoring Interval | 5 minutes |
2. 通知先に自分のメールを入れる
3. サーバーで `docker compose -f compose.prod.yml stop otp` を実行し、メールが届くことを確かめたら `… start otp` で戻す（公開前に行う）

## 費用の見込み（2026-12-28 〜 2027-03-15）

| 項目 | 金額（税別） |
|---|---:|
| Lightsail 4GB（月 24 ドル。時間で数え、月 24 ドルが上限）12 月 4 日分 | 約 3 ドル |
| 1 月・2 月 | 48 ドル |
| 3 月 15 日分 | 約 12 ドル |
| 固定 IP（サーバーに付けている間） | 0 ドル |
| 送ったデータ量（月 4TB まで込み。1 人 1MB・1 日 100 人としても月 3GB ほどで、0.1% 未満） | 0 ドル |
| 名前（sslip.io）・証明書・UptimeRobot の無料プラン | 0 ドル |
| **合計** | **約 63 ドル**（消費税 10% を足すと約 69 ドル） |

AWS のクレジット 100 ドルに収まる見込み。残高と有効期限は、AWS の請求の画面（Billing → Credits）で人が確かめる。
データ量は、トップを開いて自治体向けの地図まで見ると約 0.45MB（2026-12-28 に本番で測定。背景の地図は国土地理院から届くので数えない）。結果を見る分を足し、多めに 1 人 1MB とした。
料金は [Lightsail の料金表](https://aws.amazon.com/lightsail/pricing/)（2026-12-28 に確認）。スナップショットを取ると別に料金がかかる。
**3/15 を過ぎて消し忘れると、月 24 ドルがかかり続ける。**

## 7. 公開を終える【人・2027-03-15 より後】

1. 監視を止める（先に止めないとメールが来続ける）
2. サーバーで `docker compose -f compose.prod.yml down`
3. 事業者の画面で、サーバー・固定 IP・スナップショット・CDN を消す。**止めただけでは料金がかかり続ける**
4. DNS のレコードを消す。ドメインの自動更新を切る
5. 翌月の請求が 0 円になったことを確かめる
