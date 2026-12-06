<div align="center">

# Shared Agent Memory

**Antigravity・Codex CLI・Devin CLI・Claude Code・Cursor など、あらゆる MCP 対応 AI エージェントで「1つのローカル共通記憶」を共有するハーネス。**

[![CI](https://github.com/Itaru372/shared-agent-memory/actions/workflows/ci.yml/badge.svg)](https://github.com/Itaru372/shared-agent-memory/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0%20(stdlib%20only)-brightgreen.svg)](#なぜ-shared-agent-memory-なのか)
[![MCP Compatible](https://img.shields.io/badge/MCP-stdio%20(NDJSON%20%2B%20LSP)-purple.svg)](#mcp-ツールとリソース)

**[English](README.md)** | **日本語**

</div>

---

「さっき Claude Code に教えた好みを、また Codex に言い直す」「Antigravity で直したバグの原因を Devin が知らない」——そんな**エージェント間の記憶分断**を終わらせるためのローカルファースト共通記憶システムです。

すべての AI エージェントが `~/.shared-memory/` という**単一の正本（Single Source of Truth）**を参照・更新します。
実体は人間がそのまま読んで編集できる **Markdown + Git**、検索は **SQLite WAL + FTS5（日本語バイグラム対応）**、さらに **ライフサイクルフックによる自動注入＆非同期キャプチャ** と **外部依存ゼロのデュアルフレーミング MCP サーバー** を備えています。

---

## 30秒で導入 — エージェントにこれをコピペするだけ

すでに **Antigravity / Claude Code / Codex CLI / Devin CLI / Cursor** のいずれかを使っているなら、以下のプロンプトをそのままチャットに貼るだけで、クローン・インストール・設定バックアップ・ヘルスチェック・動作確認まで自動で完了します：

```text
https://github.com/Itaru372/shared-agent-memory をこのマシンに導入して、使っている AI エージェントと連携してください。

1. https://github.com/Itaru372/shared-agent-memory をローカル（例: ~/.local/share/shared-agent-memory）に clone（既存なら pull）してください。
2. まず `python3 install.py --dry-run` を実行して、このマシン上で検出されたエージェント（Antigravity / Codex / Devin / Claude Code / Cursor）を確認してください。
3. `python3 install.py --lang ja` を実行してください（既存の設定ファイルには自動で `.bak-shared-memory` バックアップが作られます）。
4. `python3 ~/.shared-memory/harness/cli.py doctor` を実行し、`"healthy": true` になることを確認してください。
5. `python3 ~/.shared-memory/harness/mcp_server.py --agent test` に対して `initialize` → `tools/call` (`memory_status`) の疎通確認を行い、連携されたエージェント一覧とヘルスチェック結果を報告してください。
```

> **自分で3コマンドで入れたい場合：**
> ```bash
> git clone https://github.com/Itaru372/shared-agent-memory.git ~/.local/share/shared-agent-memory
> python3 ~/.local/share/shared-agent-memory/install.py --lang ja
> python3 ~/.shared-memory/harness/cli.py doctor
> ```
> 必要なのは **Python 3.9+**（と任意の Git）だけ。`pip install` も Docker も Node.js も外部 API キーも不要です。

---

## なぜ Shared Agent Memory なのか？（他ツール・競合との違い）

既存の AI エージェント向けメモリツールには、大きく分けて 2 つの課題がありました。
1. **重いクラウド／DB スタック系**：Vector DB・Graph DB・LLM 抽出パイプラインを動かすため、API コストや Docker 管理が発生し、中身もブラックボックス化しやすい。
2. **単一エージェント専用／簡易ストア系**：1つの CLI にしか対応していない、日本語の部分一致検索が弱い、起動時にコンテキストを圧迫する、シークレットを誤って保存してしまう。

**Shared Agent Memory** は、複数のコーディングエージェントを使い分ける開発者の現場から生まれました。

### 競合プロジェクトとの比較表

| 比較項目 | **Shared Agent Memory** | **Mem0 / OpenMemory** | **Graphiti (Zep)** | **claude-mem** | **Basic Memory** | **公式 MCP `server-memory`** |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **複数エージェント間の完全共有** | **標準対応**（Antigravity / Codex / Devin / Claude Code / Cursor） | アプリ/API 向け | アプリ/API 向け | Claude Code 特化 | MCP クライアント | MCP クライアント |
| **ランタイム依存パッケージ** | **0個（Python 3.9+ 標準ライブラリのみ）** | Python/Node + Vector DB + LLM | Neo4j / FalkorDB + LLM | SQLite + Chroma + ランタイム | Python / `uv` + 依存群 | Node.js / npm |
| **クラウド・LLM API 費用** | **$0（完全ローカル）** | LLM + Embedding API（または有料プラン） | LLM + Embedding API | ローカル or LLM 圧縮 | $0（ローカル） | $0（ローカル） |
| **データの正本（Source of Truth）** | **Markdown + YAML frontmatter + 自動 Git** | Vector / DB レコード | Graph DB ノード/エッジ | SQLite + Vector DB | Markdown ファイル | 単一 JSONL ファイル |
| **日本語・CJK 全文検索** | **専用 CJK バイグラム列 + NFKC + 安全な `LIKE` フォールバック** | Embedding モデル依存 | Embedding モデル依存 | ベクトル検索依存 | 標準 SQLite | 単純文字列一致 |
| **プロジェクト別 (`cwd`) 優先度ブースト** | **作業ディレクトリ一致でスコア 2.4 倍** | 手動フィルタ | 手動クエリ | プロジェクト/セッション別 | 手動検索 | なし |
| **ライフサイクルフック** | **非ブロッキング `SessionStart` 注入 ＋ 別プロセス非同期キャプチャ** | なし（アプリ SDK） | なし（アプリ SDK） | Claude Code フック | なし | なし |
| **起動時のトークン節約設計** | **11.5 KB 上限の `core.md` 自動コンパイル**＋`cwd` 要約 | Top-K 取得 | グラフ検索取得 | 圧縮履歴 | 手動読み込み | 全グラフ出力 |
| **シークレット自動マスク（防御）** | **保存・更新・アーカイブ・ログ出力時に API キー/JWT/PW を自動マスク** | 標準なし | 標準なし | 標準なし | なし | なし |
| **MCP 通信互換性 & ホットリロード** | **NDJSON ＋ `Content-Length` (LSP) 両対応 ＋ コード自動リロード** | HTTP / MCP | MCP サーバー | ローカルプロセス / MCP | FastMCP | stdio MCP |
| **自己診断・自己修復** | **`doctor --fix`、SQLite WAL、スキーマ世代ガード、Git 監査** | DB 依存 | DB 依存 | DB 依存 | 再インデックス | 手動編集 |

### 現場で効く 8 つの強み

1. **完全ゼロ依存（Zero Dependencies）**：Python 3.9+ の標準ライブラリだけで動作します。`pip` の環境汚染も仮想環境トラブルも Docker 常駐も一切ありません。
2. **エージェントをまたぐ記憶の引き継ぎ**：Antigravity で決めた UI 方針を Claude Code がそのまま参照し、Codex CLI で踏んだビルドエラーの回避策を Devin が事前に知っている状態を作れます。
3. **正本は Markdown、SQLite は使い捨て高速インデックス**：すべての記憶は `entries/` 配下の読みやすい `.md` ファイルとして保存され、自動でローカル Git にコミットされます。`index.sqlite` を消しても `cli.py rebuild` で即座に完全復元できます。
4. **日本語がちゃんと引ける FTS5 設計**：SQLite 標準の `unicode61` トークナイザだけでは日本語の部分一致が通りにくい問題を、**正規化（NFKC）＋ CJK 2文字バイグラム専用列 ＋ BM25 重み付け ＋ `cwd` 2.4倍ブースト ＋ エスケープ済み `LIKE` フォールバック**で解決しています。
5. **コンテキストウィンドウを圧迫しない**：セッション開始時は **最大 11,500 バイト** に自動圧縮された `core.md` だけを注入。検索も抜粋スニペット（`«一致箇所»`）中心のコンパクト JSON で返し、複数件まとめ読み（`memory_read(ids=[...])`）にも対応しています。
6. **エージェントの終了を絶対に待たせないフック設計**：`Stop` / `SessionEnd` では即座にデタッチされたバックグラウンドワーカーを起動し、`fcntl.flock` 排他制御と SHA-256 ターン指紋で重複保存を防ぎながら記録します。フックの失敗がエージェント本体を止めることはありません。
7. **うっかりミスを防ぐシークレット自動マスク**：OpenAI / Anthropic / Google / GitHub / Slack / AWS キー、秘密鍵、JWT、Bearer トークン、`password=` などを検知して `[REDACTED_*]` に置換してからディスクに書きます。
8. **どの MCP クライアントでも繋がる堅牢な stdio サーバー**：改行区切り JSON-RPC（NDJSON）と LSP 形式の `Content-Length` フレーミングの両方を自動判別し、さらに `store.py` 等の更新を検知して無停止ホットリロードします。

### 逆に、他ツールを選ぶべきケース

- **マルチテナント SaaS アプリのエンドユーザー記憶基盤**を作りたいなら **Mem0** が適しています。
- 変化し続けるエンティティ間の関係性を **時系列ナレッジグラフ（Neo4j 等）** で管理したいなら **Graphiti (Zep)** が強力です。
- **自分のマシン上の複数コーディングエージェント間で、無料・高速・安全・可視化可能な共通記憶を共有したい**なら、**Shared Agent Memory** が最適です。

---

## アーキテクチャ

```mermaid
flowchart LR
    subgraph Agents["AI コーディングエージェント"]
        A1["Antigravity"]
        A2["Codex CLI"]
        A3["Devin CLI"]
        A4["Claude Code"]
        A5["Cursor / 各種 MCP"]
    end

    subgraph Interface["ゼロ依存インターフェース層"]
        MCP["mcp_server.py<br/>(stdio NDJSON + Content-Length<br/>ホットリロード + 7ツール)"]
        HOOK["hook_bridge.py<br/>(SessionStart 注入 +<br/>デタッチ非同期キャプチャ)"]
        CLI["cli.py<br/>(doctor / search / rebuild / logs)"]
    end

    subgraph Engine["ストアエンジン (store.py + log_util.py)"]
        LOCK["fcntl.flock +<br/>シークレットマスク +<br/>内容ハッシュ重複排除"]
        MD["entries/**/*.md<br/>(唯一の正本)"]
        GIT["ローカル Git<br/>(自動変更履歴)"]
        SQL["index.sqlite (WAL)<br/>FTS5 + 日本語バイグラム"]
        CORE["core.md<br/>(11.5 KB 起動ブリーフ)"]
    end

    OBS["任意: Obsidian ミラー<br/>(一方向差分同期)"]

    A1 & A2 & A3 & A4 & A5 <--> MCP
    A1 & A2 & A3 & A4 --> HOOK
    MCP & HOOK & CLI --> LOCK
    LOCK --> MD
    MD --> GIT
    LOCK --> SQL
    LOCK --> CORE
    MD & CORE -.-> OBS
```

---

## MCP ツールとリソース

`harness/mcp_server.py` は **7 つのツール** と **1 つのリソース（`memory://core`）** を提供します。

| ツール名 | 役割 | 主な特徴 |
| :--- | :--- | :--- |
| `memory_get_context` | 起動コンテキスト取得 | `core.md` ＋ 現在の `cwd` / `query` に近い記憶をバイト上限内で返却。 |
| `memory_search` | 横断全文検索 | 2段階 FTS5（厳格 AND → 緩和 OR → `LIKE`）、日本語バイグラム、`cwd` 優先度、スニペット表示、`include_body` 対応。 |
| `memory_read` | 本文の読み取り | 単一 `id` または配列 `ids`（最大10件一括取得）に対応。 |
| `memory_save` | 新規保存 / Upsert | `upsert_key` による上書き統合、SHA-256 重複排除、シークレットマスク、`core.md` 再生成、Git コミット。 |
| `memory_update` | 更新・追記 | 本文置換または `append` 追記、タグ/キーワード統合、アーカイブ済み記憶の自動復帰。 |
| `memory_forget` | アーカイブ（論理削除） | `entries/archive/` へ退避し検索対象から除外（Git 履歴とマスク済み理由は保持）。 |
| `memory_status` | 状態・統計確認 | 種別・エージェント別件数、スキーマバージョン、直近エラー、ホットリロード状態を返却。 |

---

## インストーラー・CLI リファレンス

### `install.py` の主なオプション

```bash
python3 install.py [OPTIONS]
```

| オプション | 既定値 | 説明 |
| :--- | :--- | :--- |
| `--root PATH` | `~/.shared-memory` | 記憶ストアの保存先を変更（`SHARED_MEMORY_HOME` でも指定可）。 |
| `--home PATH` | `~` | エージェント設定を探すホームディレクトリを指定。 |
| `--agents LIST` | `auto` | `auto`, `none`, または `antigravity,codex,devin,claude-code,cursor` をカンマ指定。 |
| `--link` | `false` | `harness/` をコピーせず、clone したリポジトリへシンボリックリンク。 |
| `--no-hooks` | `false` | MCP サーバーのみ登録し、ライフサイクルフックは設定しない。 |
| `--no-rules` | `false` | `AGENTS.md` / `CLAUDE.md` / ルールファイルへの追記をスキップ。 |
| `--lang en\|ja` | `en` | インストールするエージェント用ルールの言語（日本語にする場合は `--lang ja`）。 |
| `--python PATH` | `sys.executable` | 生成する設定に埋め込む Python 3 パス。 |
| `--dry-run` | `false` | ファイルを書き換えず、実行予定内容だけ JSON 出力。 |

### `cli.py` の主なサブコマンド

- `status` — 記憶件数・種別内訳・エージェント別内訳・エラーサマリを表示
- `search "キーワード" [--cwd PATH] [--kind KIND]` — 日本語バイグラム＋CWDブースト検索
- `read <id> [--raw]` — エントリ詳細（または Markdown 本文のみ）を表示
- `context [--cwd PATH]` — セッション開始時に注入されるブリーフを確認
- `save` / `update` / `forget` — CLI やスクリプトからの直接登録・更新・アーカイブ
- `rebuild` — `entries/**/*.md` から `index.sqlite` と `core.md` を完全再構築
- `doctor [--fix]` — SQLite/FTS5 整合性・ディスクとの乖離・未コミット変更・古い MCP プロセスを診断（`--fix` で自動修復）
- `logs [--kind errors|mcp|hooks]` — 構造化 JSONL ログの確認
- `migrate-codex` — 既存の `~/.codex/memories/` を破壊せず安全にインポート
- `sync-obsidian [--target DIR]` — Obsidian Vault へ一方向差分ミラーリング

---

## オプション機能：Obsidian 連携（Mac・スマホ閲覧）

`~/.shared-memory/` を正本のまま維持しつつ、Mac 上の iCloud Drive や任意の Obsidian Vault へ自動ミラーリングできます（閲覧専用）。

```bash
# 手動同期
python3 ~/.shared-memory/harness/cli.py sync-obsidian --target "/path/to/ObsidianVault/Shared Memory"

# 保存・更新のたびに自動差分同期したい場合
export SHARED_MEMORY_OBSIDIAN_DIR="/path/to/ObsidianVault/Shared Memory"
export SHARED_MEMORY_OBSIDIAN_LANG="ja"
```

変更があったファイルだけを原子的に書き換えるため、iCloud 同期の負荷も最小限に抑えられます。無効化したい場合は `SHARED_MEMORY_OBSIDIAN_AUTO=0` を設定します。

---

## 動作環境・テスト・ライセンス

- **対応 OS**: macOS / Linux / Windows (WSL) ※ `fcntl.flock` を使用するためネイティブ Windows は非対応
- **必要な環境**: Python 3.9+（Git は任意・推奨）
- **テスト実行**:
  ```bash
  python3 -m py_compile harness/*.py install.py tests/*.py
  python3 -m unittest discover -s tests -v
  ```
- **ライセンス**: [MIT License](LICENSE) — 個人利用・商用利用・改変・再配布すべて自由です。
