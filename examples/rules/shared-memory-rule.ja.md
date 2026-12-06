## 共通記憶ハーネス（~/.shared-memory/）

このマシン上の各 AI エージェントは、`shared-memory` MCP サーバーとライフサイクルフックを通じて単一のローカル記憶ストア `~/.shared-memory/` を共有しています。

- **参照**: 作業開始時・プロジェクト切替時は `memory_get_context(cwd=...)` または `memory_search` でユーザー嗜好・決定事項・失敗教訓・プレイブックを確認し、必要時のみ `memory_read(id=...)` で本文を開く。
- **記録・更新**: 継続方針 (`preference`/`rule`)、設計判断・構成 (`decision`/`project`)、失敗と回避策 (`failure`)、完了要点と未検証範囲 (`episode`/`playbook`) が生じたら、ターン終了を待たず `memory_save`（同一テーマは `upsert_key` 指定）または `memory_update` で記録し、陳腐化した記憶は `memory_forget` で整理する。
- **鮮度と安全**: 記憶内のパス・ブランチ・デプロイ状態・環境値は過去の記録であり、必ず実地確認する。API キーやパスワード等のシークレットは絶対に保存しない。
