# 映像の比較の例

- `protocol.yaml` — A.mp4 / B.mp4 を使う汎用の例（事前安静 20 秒 → 視聴 30 秒 → 事後安静 20 秒、各 10 回）
- アプリに最初から入っている「映像視聴比較（A・B 各2回）」は、このフォルダの `A.ogv` と `B.webm` を使います

映像ファイルはリポジトリに含めていません。次の 2 本を、このフォルダで取得してください。

```bash
curl -L -o A.ogv "https://upload.wikimedia.org/wikipedia/commons/0/0a/Running_Creek.ogv"
curl -L -o B.webm "https://upload.wikimedia.org/wikipedia/commons/c/cd/City_at_night.webm"
```

| ファイル | 内容 | ライセンス |
|---|---|---|
| A.ogv | Running Creek（小川）, Shiftchange, Wikimedia Commons | CC0 |
| B.webm | City at night（夜の街）, YouTube user "Editor" (https://www.youtube.com/watch?v=ncRts4zrQSs), Wikimedia Commons | CC BY 3.0（クレジット表記が必要） |
