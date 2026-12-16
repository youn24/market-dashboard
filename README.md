# 相場ダッシュボード

スマホ向け1画面の日本語・ダークテーマの相場ダッシュボード。GitHub Pages で配信します。

## 構成
```
├── site/                     GitHub Pages で配信するフォルダ
│   ├── index.html / style.css / app.js   data/data.json を読んで描画（画像は data URI で埋め込み）
│   ├── data/data.json        取得スクリプトが書き出すデータ
│   └── .nojekyll
├── scripts/fetch_data.py     データ取得（Python標準ライブラリのみ・APIキー不要）
├── data/sozai/               シビルの注目ライン素材
└── .github/workflows/
    ├── update-dashboard.yml  15分おきに起動し、必要なグループだけ更新して data.json をコミット → Pages を再配信
    └── pages.yml             main への push で site/ を Pages に配信
```

## データ源
| 項目 | 取得元 |
|---|---|
| ドル円 DEXJPUS / WTI原油 DCOILWTICO / 米10年債 DGS10 | FRED（セントルイス連銀）日次CSV |
| ビットコイン | CoinGecko 無料API（Data provided by CoinGecko） |
| 暗号資産 恐怖・強欲指数 | alternative.me |
| FOMC確率 | Kalshi / Polymarket |
| 日経平均・日経VI・日経平均先物・VIX・S&P500・NASDAQ・金・CNN恐怖指数 | 数値は載せず公式ページへのリンクのみ |

## 更新間隔
- FRED（日次）: 1日3回（07:00 / 12:00 / 18:00 JST）
- CoinGecko（BTC）・予測市場: 30分おき
- 暗号資産 恐怖・強欲指数: 1日2回（07:00 / 18:00 JST）

投資判断はご自身で。
