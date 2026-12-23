# 2083 PCFウィークリートラッカー（GitHub Actions自動更新版）

NEXT FUNDS 日本成長株アクティブ上場投信（2083）の東証PCFを毎営業日 自動取得し、
組入銘柄の保有比率・増減をグラデーション付きで可視化するダッシュボードです。

- 取得元: `https://inav.ice.com/pcf-download/2083.csv`
- 自動実行: GitHub Actions（`.github/workflows/daily.yml`）
- 公開: GitHub Pages（`index.html`）
- 履歴データ: `data/history.json`（Actionsが毎回追記）

---

## セットアップ手順

### 1. GitHubアカウントを作る（既にあればスキップ）
https://github.com/join

### 2. 新しいリポジトリを作成する
- 右上の「+」→「New repository」
- 名前は何でもOK（例: `pcf-2083-tracker`）
- **Public** を推奨します（PCFはもともと東証が一般公開している情報なので、Publicにしても情報の機密性に問題はありません。Privateだと環境によってGitHub Pagesが使えない場合があります）
- 「Add a README file」のチェックは外したままで大丈夫です（このフォルダに既にREADMEがあるため）

### 3. このフォルダの中身をそのままアップロードする
リポジトリのトップページで「uploading an existing file」（または「Add file」→「Upload files」）を選び、
このフォルダの中身をフォルダ構成を保ったままドラッグ＆ドロップしてください。

```
（リポジトリのルート）
├── index.html
├── README.md
├── data/
│   └── history.json
├── scripts/
│   └── fetch_and_update.py
└── .github/
    └── workflows/
        └── daily.yml
```

> ブラウザの「Upload files」はフォルダ構成をそのまま反映してくれますが、うまくいかない場合は
> GitHub Desktop（無料アプリ）を使ってこのフォルダをそのままPushするのが一番簡単です。

### 4. Actionsが有効になっているか確認する
リポジトリの「Actions」タブを開きます。初回は確認画面が出る場合があるので
「I understand my workflows, go ahead and enable them」を押してください。

### 5. まず手動で1回動かしてみる（重要）
「Actions」タブ →「Update PCF history (2083)」をクリック →
右側の「Run workflow」ボタン →「Run workflow」を押す。

1分ほどで実行が終わります。緑のチェックが付けば成功です。
赤い×が付いた場合はログを開いてエラー内容を見てください
（PCFサイト側がスクリプトからのアクセスをブロックしている可能性があります。
その場合はログの内容を教えてもらえれば、ヘッダーの調整など一緒に対応できます）。

成功すると `data/history.json` に新しいスナップショットが自動でコミットされます。

### 6. GitHub Pagesを有効にする
「Settings」タブ →左メニュー「Pages」→
「Build and deployment」の「Source」を **「Deploy from a branch」** に設定 →
Branch を **`main`** / **`/ (root)`** にして「Save」。

数分後、ページ上部に表示されるURL
（`https://<あなたのユーザー名>.github.io/<リポジトリ名>/`）でダッシュボードが見られます。

### 7. 完了
これで平日16:00 JST頃に自動更新されるようになりました。
気になったときにそのURLをブラウザで開くだけで、最新の保有比率と増減（赤=増加/青=減少のグラデーション）が確認できます。

---

## よくあること・トラブルシュート

- **スケジュール実行が動いていない気がする** → GitHubの仕様で、60日間コミットが無いリポジトリは
  自動的にscheduled cronが停止します。Actionsが毎日コミットしている限りは問題になりません。
- **実行時刻が多少前後する** → GitHub Actionsのcronは混雑時に数分〜十数分ずれることがあります。
  時間に厳密な用途ではないため、通常は問題ありません。
- **ダウンロードが失敗する** → `inav.ice.com` 側がリクエスト元（GitHubのサーバー）をブロックしている
  可能性があります。Actionsのログに出るエラー内容を見て調整します
  （User-Agentの変更や、別の取得経路の検討など）。
- **別のETFコードに変えたい** → `.github/workflows/daily.yml` の
  `python scripts/fetch_and_update.py` の後ろにコード（例: `2084`）を追記してください。
  例: `run: python scripts/fetch_and_update.py 2084`
- **失敗したら通知が欲しい** → GitHubはデフォルトで、Actionsの実行が失敗すると
  登録メールアドレスに通知を送ります。追加設定は不要です。

---

## ファイルの役割

| ファイル | 役割 |
|---|---|
| `scripts/fetch_and_update.py` | PCFを取得・解析し `data/history.json` に追記するPythonスクリプト |
| `.github/workflows/daily.yml` | 毎営業日16:00 JSTにスクリプトを実行するGitHub Actions設定 |
| `data/history.json` | 日付ごとの組入銘柄スナップショットの履歴（自動更新される） |
| `scripts/compute_changes.py` | `data/history.json` から、1口あたりの保有株数で前日比と急な買い増しの候補を計算するスクリプト |
| `data/changes.json` | 計算結果（機械向け）。Actionsが毎回書き直す |
| `data/changes.md` | 計算結果の要約（人とClaudeが読む）。Actionsが毎回書き直す |
| `scripts/fetch_rates.py` | 公的機関が公開している金利を取得し、利下げの目安を計算するスクリプト |
| `.github/workflows/rates.yml` | 平日の朝（7:20と9:50 JST）に金利の記録を更新するGitHub Actions設定 |
| `data/rates.csv` | 金利の毎日の記録（日本時間の日付ごとに1行） |
| `data/rates_latest.md` | 最新の金利の要約（朝の定期タスクが読む） |
| `index.html` | `data/history.json` を読み込んで表示するダッシュボード（GitHub Pagesで公開） |

---

## 売買の変化の自動計算（changes.json / changes.md）

毎回の取得のあとに `scripts/compute_changes.py` が動き、次の2つを計算します。Claudeの定期タスクは、この結果を読んで文章やスライドを作るだけにして、同じ計算を毎回しなくて済むようにするためのものです。

- **前日比**：最新と1つ前の記録を比べ、新規・除外・1口あたり株数で±20%以上の増減・現金比率の変化を出します（毎朝の売買メモと同じ基準）。
- **急な買い増しの候補**：直前に±3%以内で15営業日以上（記録のある日で数えます）動かず、そのあと直近5営業日のどこかで1日に15%を超えて増えた銘柄（毎週土曜のチェックと同じ基準）。動かなかった期間が長く、増え方の大きい順に並べます。

基準の数字はスクリプトの冒頭で変えられます。取り上げ済みの銘柄を除く判断や、なぜその銘柄かの見立ては、これまでどおりClaudeが行います。

---

## 金利の記録（rates.csv / rates_latest.md）

平日の朝に `scripts/fetch_rates.py` が動き、公的機関が公開している金利だけを記録します。朝の定期タスクがFedWatchの数字をニュースから探す手間を減らすためのものです。

| 数字 | 取得元 | 利用条件 |
|---|---|---|
| 誘導目標の範囲・実効FF金利（EFFR） | ニューヨーク連銀のAPI | 自動取得・再利用可。出典「Content from the New York Fed subject to the Terms of Use at newyorkfed.org」を表記 |
| 米国債利回り（1か月〜10年） | 米財務省（Daily Treasury Par Yield Curve Rates） | 米国政府の公表データ |
| 日本国債金利（2年・5年・10年） | 財務省「国債金利情報」 | 公共データ利用規約 第1.0版。出典「財務省ウェブサイト」を表記 |

- **利下げの目安**：次回FOMCをまたぐ短期国債の利回りから、会合後の金利を逆算して出す概算です。CMEのFedWatchとは別物で、±40ポイントほどぶれます。方向を見る目安として使ってください。FOMCの予定はスクリプトの冒頭に書いてあるので、年に1回見直します。
- **時刻のずれ**：米国の数字は前日（米国時間）の値、日本国債は公表が翌営業日9:30ごろなので、朝の時点では1日前の値です。それぞれの数字に元データの日付をつけています。
- **扱わないもの**：VIX・S&P500・ハイイールド債など民間会社のデータは、公開リポに置けないので記録しません。CMEとCNNのサイトは自動取得を断っているので使いません。
