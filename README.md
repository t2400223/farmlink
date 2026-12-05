# Farm Link（レストラン委託管理システム）

外部設計書の第2章〜第4章（12/2の面談のあと版）にそって作った Django アプリです。

## 動かし方

```
py -m venv .venv
.venv\Scripts\python -m pip install django==6.1.4
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py seed_demo      # お試しデータ
.venv\Scripts\python manage.py runserver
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
