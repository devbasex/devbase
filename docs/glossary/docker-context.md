# 用語集: docker の接続先（`docker-context`）

この文書は `docs/glossary/glossary.json` から作る。手で直さない。索引は `docs/glossary.md` にある。

devbase がどの docker daemon を操作するか（docs/specifications/remote-docker-context.md）

| 語 | 識別子 | 意味 | 廃止した語 | 廃止した識別子 | SSOT |
| --- | --- | --- | --- | --- | --- |
| docker context | — | docker CLI が daemon への接続先を名前で切り替える仕組み（docker context ls の名前） | — | — | `docs/specifications/remote-docker-context.md` |
| 現在の context | — | DOCKER_CONTEXT と DOCKER_HOST を外した環境で docker context show が返す名前 | — | — | `docs/specifications/remote-docker-context.md` |
| 解決した context | — | 優先順位に従って devbase が決めた context 名。未指定なら None（従来どおり CLI に委ねる） | — | — | `docs/specifications/remote-docker-context.md` |
| リモート扱い | — | 解決した context が None でなく、現在の context と異なる（または現在の context を取得できない）状態 | — | — | `docs/specifications/remote-docker-context.md` |
| ローカル扱い | — | リモート扱いでない状態。従来と同じ振る舞い | — | — | `docs/specifications/remote-docker-context.md` |
