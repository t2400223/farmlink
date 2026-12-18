# Farm Link（レストラン委託管理システム）

外部設計書の第2章〜第4章（12/2の面談のあと版）にそって作った Django アプリです。

## 動かし方

Windows：

```
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py seed_demo      # お試しデータ
.venv\Scripts\python manage.py runserver
```

Linux・Mac（大学の演習室の PC など）：

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_demo
.venv/bin/python manage.py runserver
```

ブラウザで http://127.0.0.1:8000/ を開く。

| だれ | ID | パスワード |
|---|---|---|
| 店員 | agile-sato | farmlink-pass |
| 農家（山田農園） | yamada | farmlink-pass |
| 農家（北杜ファーム） | hokuto | farmlink-pass |
| 管理画面（/admin/） | admin | farmlink-admin |

## テスト

```
.venv\Scripts\python manage.py test farmlink
```

## 授業サーバへのデプロイ（チーム C2）

公開先は http://c2.sdpl2.kki.yamanashi.ac.jp 。c2 はチームで共有しているので、デプロイの前にチームに声をかける。

```
git remote add dokku dokku@sdpl2.kki.yamanashi.ac.jp:c2   # 最初の1回だけ
git push origin main      # GitHub に保存
git push dokku main       # 授業サーバに公開
```

`git push dokku main` でサーバが次を自動で行う：パッケージのインストール（requirements.txt）、
collectstatic、`migrate` と `seed_demo`（Procfile の release。データがあれば何もしない）、gunicorn の起動。

| サーバでの設定 | 中身 |
|---|---|
| データベース | `/app/data/db.sqlite3`（再デプロイしても消えない） |
| SECRET_KEY | 環境変数 `DJANGO_SECRET_KEY` か、最初の起動時に `/app/data/secret_key` に作るもの |
| DEBUG | サーバでは False（`/app/data` があればサーバとみなす） |
| CSS などの静的ファイル | whitenoise が配信する |

動かないときは `ssh dokku@sdpl2.kki.yamanashi.ac.jp logs c2` でログを見る。
お試しアカウントのパスワードは README に載っているので、本番で使うときは変えること。

## ファイルのしくみ

| ファイル | 中身 |
|---|---|
| farmlink/models.py | データ（取引先・商品・入庫・取引記録・精算）。在庫は取引記録を足し引きして計算する |
| farmlink/services.py | 業務の処理（入庫・販売・精算・原価の変更）。テストはここを中心に書く |
| farmlink/views.py | 画面。店員用と農家さん用（見るだけ）に分かれる |
| farmlink/templates/farmlink/ | 画面のHTML |
| farmlink/static/farmlink/app.css | 画面の見た目 |
| farmlink/tests.py | テスト |

## 面談で決まったことの入れ方

- 商品登録 → 入庫登録。農家さんを選んでから商品を次々に追加し、最後にサイン
- 承認はメニューになし。入庫と精算の最後にサインをもらう
- 廃棄目安日はなし。「最後の入庫日」を出す
- 精算は期間ではなく「まだ精算していない取引」で計算。取引ごとに記録したときの原価で払う
- 農家さんの画面は見るだけ（RFP）
- 原価を変えるときは、まだ精算していない分があれば先に精算する（RFP）
