# 世界の国名・現地読み (Country Endonyms)

**▶ 今すぐ開く: https://u1corn-works.github.io/country-endonyms/**

世界の国の「国名・その国の人・形容詞（〜の）」を、その国の言葉の綴りと読みで調べ、音声で聞ける単一HTMLのツール。

- 地域タブと検索で国を絞り込み、各国のカードから現地語の表記を確認
- 人の声の録音（Wikimedia Commons / Lingua Libre・Wiktionary）と、ブラウザの読み上げ音声の両方で再生
- 再生速度（ゆっくり / 標準 / 速め）切り替え、ダークモード対応
- 外部ライブラリなし。HTMLファイル1つで動く

## オフライン版を作る

`fetch_voices.py` は、録音を Wikimedia Commons から取得して HTML の中に埋め込み、
ネットがなくても再生できる `country-endonyms-offline.html` を生成するスクリプト（Python 3.8+、追加ライブラリ不要）。

```powershell
python fetch_voices.py
```

取得には20〜40分ほどかかる。途中で止めても `voices_cache.json` から続きを再開できる。

## 録音の出典

録音は Wikimedia Commons 上の各ファイルのライセンスに従う。各録音の出典ページはアプリ内の「出典」リンクから確認できる。
