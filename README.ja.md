<div align="center">

# Shared Agent Memory

**すべての AI コーディングエージェントに、ひとつのローカル記憶を。**  
*どのエージェントで記録した知見も、すべてのエージェントからミリ秒で参照。外部依存ゼロ・API コストゼロ・完全ローカル完結。*

[![CI](https://github.com/Itaru372/shared-agent-memory/actions/workflows/ci.yml/badge.svg)](https://github.com/Itaru372/shared-agent-memory/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-stdlib%20only-brightgreen.svg)](#なぜ-shared-agent-memory-なのか)
[![MCP](https://img.shields.io/badge/MCP-stdio%20NDJSON%20%2B%20LSP-purple.svg)](#mcp-ツールおよびリソース)

[English](README.md) · **日本語**

[クイックスタート](#クイックスタート) · [設計思想](#なぜ-shared-agent-memory-なのか) · [他ツールとの比較](#他ツールとの比較) · [アーキテクチャ](#アーキテクチャ) · [MCP ツール](#mcp-ツールおよびリソース) · [CLI](#インストーラーcli-リファレンス)

</div>

---

## なぜ Shared Agent Memory なのか

現代の開発現場では、ひとつの AI ツールだけで完結することは稀です。**Antigravity** で設計を練り、**Claude Code** でリファクタリングし、**Codex CLI** でビルド検証を回し、**Devin CLI** に調査を任せ、**Cursor** で微調整する——しかしツールを切り替えるたび、開発ルールや過去の設計判断はゼロから説明し直すことになります。

既存のメモリ基盤の多くは、**重いインフラ依存**（Vector DB・Graph DB・Docker・継続的な LLM API 課金・ブラックボックス化した埋め込み表現）か、**単一エージェント専用の簡易実装**（日本語検索の弱さやコンテキスト肥大化）かの二択を迫ります。

**Shared Agent Memory** は、その前提を覆すために設計されました。

- **複数エージェントを貫く単一の記憶**: すべてのエージェントが MCP とライフサイクルフックを通じて `~/.shared-memory/` を共有します。Codex CLI で特定した障害原因や回避策を、次に開いた Claude Code や Antigravity がセッション開始時から把握しています。
- **インフラ不要・ランニングコストゼロ**: Python 3.9+ の標準ライブラリのみで完結。`pip install`・Docker・Vector DB・常駐デーモン・外部 API キーは一切不要です。
- **正本は人間が所有する Markdown + Git**: すべての記憶は読みやすく直接編集できる Markdown ファイルとして保存され、ローカル Git に自動コミットされます。SQLite WAL + FTS5 は高速検索のためのキャッシュに徹し、いつでも Markdown から決定的に再構築できます。
- **実務に耐える検索と安全性**: 日本語・CJK 専用のバイグラム索引、作業ディレクトリ（`cwd`）一致による `2.4x` 優先度ブースト、`11.5 KB` 上限の起動ブリーフ自動圧縮、非ブロッキングなバックグラウンド記録、そしてシークレット自動マスクを標準搭載しています。

---

## クイックスタート

### 方法 1: AI エージェント経由での導入

**Antigravity**・**Claude Code**・**Codex CLI**・**Devin CLI**・**Cursor** などのチャットに以下のプロンプトを入力することで、リポジトリの取得・設定・検証までを自動的に実行できます。

```text
https://github.com/Itaru372/shared-agent-memory をこのマシンに導入し、利用中の AI エージェントと連携してください。

1. https://github.com/Itaru372/shared-agent-memory を ~/.local/share/shared-agent-memory に clone してください（既存の場合は `git pull`）。
2. まず `python3 ~/.local/share/shared-agent-memory/install.py --dry-run` を実行し、検出されたエージェントと変更予定の設定ファイルを確認してください。
3. `python3 ~/.local/share/shared-agent-memory/install.py --lang ja` を実行してください（既存設定ファイルは変更前に `.bak-shared-memory` としてバックアップされます）。
4. `python3 ~/.shared-memory/harness/cli.py doctor` を実行し、`"healthy": true` を確認してください。
5. `python3 ~/.shared-memory/harness/mcp_server.py --agent test` に対して stdio MCP の疎通確認（`initialize` -> `tools/call` `memory_status`）を行い、設定されたエージェント一覧と診断結果を報告してください。
```

### 方法 2: 手動での導入

```bash
git clone https://github.com/Itaru372/shared-agent-memory.git ~/.local/share/shared-agent-memory
python3 ~/.local/share/shared-agent-memory/install.py --lang ja
python3 ~/.shared-memory/harness/cli.py doctor
```

---

## 主な特徴

- **マルチエージェント横断の単一正本**: Antigravity・Codex CLI・Devin CLI・Claude Code・Cursor および任意の MCP クライアントが同一の `~/.shared-memory/` を参照・更新します。各エントリには `source_agent` による出自が記録されます。
- **外部依存ゼロ（標準ライブラリのみ）**: Python 3.9+ の標準ライブラリ（`sqlite3`, `fcntl`, `hashlib`, `json`, `subprocess`）のみで動作します。`pip`・仮想環境・Docker・Node.js・外部 API キーは不要です。
- **Markdown 正本と Git 監査履歴**: すべての記憶は `entries/` 配下の人間が可読・編集可能な `.md` ファイルとして保存され、ローカル Git に自動コミットされます。`index.sqlite` は使い捨てキャッシュとして `cli.py rebuild` で完全再構築できます。
- **日本語・CJK 対応のハイブリッド検索**: SQLite FTS5（`unicode61`）に加え、NFKC 正規化・専用 `cjk_bigrams` カラム・BM25 フィールド重み付け・作業ディレクトリ（`cwd`）一致による `2.4x` スコープブースト・種別重み付け・エスケープ済み `LIKE` フォールバックを組み合わせています。
- **トークン予算制御されたコンテキスト注入**: セッション開始用の `core.md` を最大 `11,500` バイトに自動コンパイルし、コンテキストウィンドウの肥大化を防ぎます。検索結果は `«一致箇所»` ハイライト付きスニペットのコンパクト JSON で返却し、最大 10 件の一括読み取り（`memory_read(ids=[...])`）にも対応します。
- **非ブロッキングなライフサイクルフック**: `hook_bridge.py` が各エージェントの出力形式差を吸収しつつ、`Stop` / `SessionEnd` でデタッチされたバックグラウンドワーカーを起動します。`fcntl.flock` による排他制御と SHA-256 ターン指紋で重複保存を防ぎ、エージェント終了を阻害しません。
- **シークレット自動マスク**: 秘密鍵、Anthropic / OpenAI / Google / GitHub / Slack / AWS の各種キー、JWT、Bearer トークン、インラインの `api_key` / `password` などを保存前および構造化ログ出力前に `[REDACTED_*]` へ自動置換します。
- **デュアルフレーミング MCP & ホットリロード**: NDJSON と `Content-Length`（LSP 形式）の双方を自動判別し、長寿命プロセスを再起動せずに `store.py` / `log_util.py` / `obsidian_sync.py` の更新をリロードします。未知の新世代 DB スキーマを開く誤動作もガードします。

---

## 他ツールとの比較

| 比較軸 | **Shared Agent Memory** | **Mem0 / OpenMemory** | **Graphiti (Zep)** | **claude-mem** | **Basic Memory** | **公式 MCP `server-memory`** |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **主な対象領域** | 複数エージェント横断のローカル開発記憶 | アプリケーション / SaaS 向けメモリ API | 時系列ナレッジグラフ | Claude Code ローカルセッション | 個人向け Markdown ナレッジベース | MCP リファレンス実装 |
| **実行時依存** | Python 3.9+ 標準ライブラリのみ | Vector DB + LLM / SaaS | Neo4j / FalkorDB + LLM | SQLite + Chroma + ランタイム | Python / `uv` + 依存パッケージ | Node.js / npm |
| **外部 API コスト** | なし（100% ローカル） | LLM + Embedding API | LLM + Embedding API | ローカル または LLM 圧縮 | なし（ローカル） | なし（ローカル） |
| **正本フォーマット** | Markdown + YAML + ローカル Git | Vector / RDB | Graph DB | SQLite + Vector ストア | Markdown ファイル | 単一 JSONL ファイル |
| **日本語・CJK 検索** | 専用 CJK バイグラム索引 + NFKC + `LIKE` フォールバック | Embedding モデル依存 | Embedding モデル依存 | Embedding モデル依存 | 標準 SQLite | 単純部分一致 |
| **作業ディレクトリ (`cwd`) ブースト** | 自動（一致時 `2.4x`） | 手動メタデータ指定 | 手動クエリ | プロジェクト / セッション別 | 手動クエリ | なし |
| **ライフサイクルフック** | `SessionStart` + 非同期デタッチ `Stop`/`SessionEnd` | なし（SDK 呼び出し） | なし（SDK 呼び出し） | Claude Code フック | なし | なし |
| **起動コンテキスト上限** | `core.md` 自動コンパイル（`11.5 KB` 上限） | Top-K 取得 | グラフ検索取得 | 圧縮サマリー | 手動読み込み | 全グラフ出力 |
| **シークレット自動マスク** | 標準搭載（エントリ + ログ） | 標準なし | 標準なし | 標準なし | なし | なし |
| **MCP 通信・リロード** | stdio（NDJSON + `Content-Length`）・ホットリロード | HTTP / MCP | MCP サーバー | ローカルプロセス / MCP | FastMCP | stdio MCP |
| **整合性診断・修復** | `doctor --fix`・SQLite WAL・スキーマガード | DB 依存 | DB 依存 | DB 依存 | 再インデックス | 手動 |

### 設計上のトレードオフと適用範囲

- **Mem0 が適しているケース**: マルチテナントなエンドユーザー向け SaaS アプリケーションにおいて、マネージドなクラウド記憶基盤や意味ベースのベクトルクラスタリングが必要な場合。
- **Graphiti (Zep) が適しているケース**: 時間軸に沿って変化するエンティティ間の関係性を、専用のグラフデータベース上で厳密に管理したい場合。
- **Shared Agent Memory が適しているケース**: macOS・Linux・WSL 上で複数の AI コーディングエージェントを併用し、無料・高速・人間可読・外部依存ゼロの共通記憶基盤を構築したい場合。

---

## アーキテクチャ

```mermaid
flowchart LR
    subgraph Agents["AI コーディングエージェント"]
        A1["Antigravity"]
        A2["Codex CLI"]
        A3["Devin CLI"]
        A4["Claude Code"]
        A5["Cursor / MCP クライアント"]
    end

    subgraph Interface["インターフェース層 (標準ライブラリのみ)"]
        MCP["mcp_server.py<br/>stdio (NDJSON + Content-Length)<br/>ホットリロード / 7ツール"]
        HOOK["hook_bridge.py<br/>SessionStart 注入 +<br/>デタッチ非同期キャプチャ"]
        CLI["cli.py<br/>doctor / search / rebuild / logs"]
    end

    subgraph Engine["ストアエンジン (store.py + log_util.py)"]
        LOCK["fcntl.flock +<br/>シークレットマスク +<br/>SHA-256 重複排除"]
        MD["entries/**/*.md<br/>唯一の正本 (Markdown)"]
        GIT["ローカル Git リポジトリ<br/>自動監査履歴"]
        SQL["index.sqlite (WAL)<br/>FTS5 + CJK バイグラム"]
        CORE["core.md<br/>11.5 KB 起動ブリーフ"]
    end

    OBS["Obsidian Vault ミラー<br/>(任意・一方向差分同期)"]

    A1 & A2 & A3 & A4 & A5 <--> MCP
    A1 & A2 & A3 & A4 --> HOOK
    MCP & HOOK & CLI --> LOCK
    LOCK --> MD
    MD --> GIT
    LOCK --> SQL
    LOCK --> CORE
    MD & CORE -.-> OBS
```

### ストアディレクトリ構成

```text
~/.shared-memory/
├── core.md                 # 自動コンパイルされる起動ブリーフ (<= 11.5 KB)
├── index.sqlite            # 再構築可能な SQLite WAL + FTS5 インデックス (gitignore 対象)
├── .git/                   # 全変更履歴のローカル Git リポジトリ
├── entries/
│   ├── profile/            # profile, preference, rule
│   ├── tips/               # tip
│   ├── projects/           # project, decision, failure
│   ├── playbooks/          # playbook
│   ├── episodes/           # episode
│   ├── rollouts/           # rollout (Codex 移行ロールアウト)
│   └── archive/            # forget() で論理削除されたエントリ
├── harness/                # デプロイされた Python モジュール群
└── state/                  # ローテーション付き JSONL ログ (errors.log, mcp.log, hooks.log) とロックファイル
```

### メモリ種別（Kinds）

| 種別 | 配置ディレクトリ | 検索重み | 用途 |
| :--- | :--- | :---: | :--- |
| `rule` | `entries/profile/` | `1.35` | 必須の制約・行動ルール |
| `preference` | `entries/profile/` | `1.30` | コミュニケーション・UI/UX・ツールの嗜好 |
| `profile` | `entries/profile/` | `1.25` | 開発者プロフィール・技術スタック・主要プロジェクト |
| `tip` | `entries/tips/` | `1.20` | 汎用ノウハウ・検証境界ルール |
| `decision` | `entries/projects/` | `1.15` | 設計判断とその根拠 |
| `failure` | `entries/projects/` | `1.15` | 障害原因・再発防止策・検証済み修正 |
| `playbook` | `entries/playbooks/` | `1.10` | 再利用可能な運用・デプロイ手順書 |
| `project` | `entries/projects/` | `1.05` | プロジェクト固有の構成・規約・状態 |
| `episode` | `entries/episodes/` | `1.00` | セッションの作業要約（手動またはフック自動記録） |
| `rollout` | `entries/rollouts/` | `0.75` | Codex 既存記憶から移行されたロールアウト要約 |

---

## MCP ツールおよびリソース

`harness/mcp_server.py` は **7 つのツール** と **1 つのリソース**（`memory://core`, `text/markdown`）を公開します。

| ツール名 | 概要 |
| :--- | :--- |
| `memory_get_context` | `core.md` と、指定された `cwd`・`query` に合致する記憶を `max_bytes` 以内で返却します。 |
| `memory_search` | 2 段階 FTS5（`strict` AND -> `relaxed` OR -> エスケープ済み `LIKE`）＋ CJK バイグラム＋ `cwd` ブーストで検索します。コンパクト JSON スニペットおよび `include_body` に対応します。 |
| `memory_read` | 単一の `id`、または最大 10 件の `ids` 配列で完全なメタデータと Markdown 本文を取得します。 |
| `memory_save` | 新規保存または `upsert_key` による上書き統合を行います。シークレットマスク・SHA-256 重複排除・FTS5 更新・`core.md` 再生成・Git コミットを自動実行します。 |
| `memory_update` | 既存エントリの本文置換または `append` 追記、タグ・キーワード統合を行います。アーカイブ済みエントリを更新した場合は自動的にアクティブへ復帰します。 |
| `memory_forget` | エントリを `entries/archive/` へ移動して検索対象から除外します（Git 履歴とマスク済みアーカイブ理由は保持）。 |
| `memory_status` | 種別・エージェント別の件数、スキーマバージョン、直近 24 時間のエラーサマリー、ホットリロード状態を返却します。 |

---

## インストーラー・CLI リファレンス

### インストーラー（`install.py`）

```bash
python3 install.py [OPTIONS]
```

| オプション | 既定値 | 説明 |
| :--- | :--- | :--- |
| `--root PATH` | `~/.shared-memory` | ストアのルートディレクトリを変更します（環境変数 `SHARED_MEMORY_HOME` でも指定可能）。 |
| `--home PATH` | `~` | エージェント設定の検出に使うホームディレクトリを指定します。 |
| `--agents LIST` | `auto` | 対象エージェントをカンマ区切りで指定します（`auto`, `none`, `antigravity`, `codex`, `devin`, `claude-code`, `cursor`）。 |
| `--link` | `false` | `harness/` をコピーせず、clone 先リポジトリへシンボリックリンクします。 |
| `--no-hooks` | `false` | MCP サーバーのみ設定し、ライフサイクルフックをスキップします。 |
| `--no-rules` | `false` | エージェント向けルール文の追記をスキップします。 |
| `--lang en\|ja` | `en` | インストールするルール文の言語を指定します。 |
| `--python PATH` | `sys.executable` | 生成するコマンドに埋め込む Python 3 実行パスを指定します。 |
| `--dry-run` | `false` | ファイルを変更せず、実行予定の操作一覧を JSON で出力します。 |

### CLI（`harness/cli.py`）

```bash
python3 ~/.shared-memory/harness/cli.py [--root PATH] <subcommand>
```

| サブコマンド | 説明 |
| :--- | :--- |
| `status` | ストア統計、スキーマバージョン、直近 24 時間のエラー状況を表示します。 |
| `search <query>` | 記憶を検索します（`--cwd`, `--kind`, `--limit`, `--no-rollouts`）。 |
| `read <id>` | エントリ JSON または Markdown 本文のみ（`--raw`）を出力します。 |
| `context` | 起動時コンテキストブリーフを生成します（`--cwd`, `--query`, `--max-bytes`）。 |
| `save` | CLI または標準入力（`--content -`）から記憶を保存・統合します。 |
| `update <id>` | 既存エントリを置換または追記更新します（`--content`, `--append`）。 |
| `forget <id>` | エントリを論理削除（アーカイブ）します（`--reason` 指定可）。 |
| `rebuild` | `entries/**/*.md` から `index.sqlite` と `core.md` を決定的に再構築します。 |
| `doctor [--fix]` | SQLite / FTS5 整合性、ディスクと DB の乖離、未コミット変更、古い MCP プロセスを診断します（`--fix` で自動修復・コミット）。 |
| `logs` | 構造化 JSONL ログを参照します（`--kind errors\|mcp\|hooks`, `--tail`, `--agent`, `--level`）。 |
| `migrate-codex` | 既存の `~/.codex/memories/` を元データ非破壊かつ冪等にインポートします。 |
| `sync-obsidian` | Obsidian Vault へ一方向差分ミラーリングを実行します（`--target DIR`）。 |

---

## エージェント別設定パス

`install.py` は既存設定ファイルを編集する前に、初回のみ `.bak-shared-memory` バックアップを作成します。手動設定用のテンプレートは [`examples/`](examples/) に収録しています。

| エージェント | MCP 設定 | ライフサイクルフック | ルールファイル | テンプレート |
| :--- | :--- | :--- | :--- | :--- |
| **Antigravity** | `~/.gemini/config/mcp_config.json` | `~/.gemini/config/hooks.json` | `~/.gemini/config/rules/shared-memory.md` | [MCP](examples/mcp/antigravity.json) / [Hooks](examples/hooks/antigravity-hooks.json) |
| **Codex CLI** | `~/.codex/config.toml` | `~/.codex/hooks.json` | `~/.codex/AGENTS.md` | [MCP](examples/mcp/codex.toml) / [Hooks](examples/hooks/codex-hooks.json) |
| **Devin CLI** | `~/.config/devin/mcp_config.json` | `~/.config/devin/config.json` | `~/.config/devin/AGENTS.md` | [MCP](examples/mcp/devin.json) / [Hooks](examples/hooks/devin-config.json) |
| **Claude Code** | `~/.claude.json` | `~/.claude/settings.json` | `~/.claude/CLAUDE.md` | [MCP](examples/mcp/claude-code.json) / [Hooks](examples/hooks/claude-code-settings.json) |
| **Cursor** | `~/.cursor/mcp.json` | — | *(任意)* | [MCP](examples/mcp/cursor.json) |

---

## オプション機能

### Obsidian Vault ミラー同期

`~/.shared-memory/` を唯一の書き込み可能な正本として維持したまま、任意の Obsidian Vault（macOS / iOS の iCloud Drive 経由を含む）へ閲覧専用ミラーを一方向同期できます。

```bash
python3 ~/.shared-memory/harness/cli.py sync-obsidian --target "/path/to/ObsidianVault/Shared Memory"
```

保存・更新時に自動差分同期を有効化する場合:

```bash
export SHARED_MEMORY_OBSIDIAN_DIR="/path/to/ObsidianVault/Shared Memory"
export SHARED_MEMORY_OBSIDIAN_LANG="ja"   # "en" または "ja"
```

UTF-8 内容に差分があるファイルのみ原子的に書き換えるため、クラウド同期の無駄な書き込みを抑制します。自動同期を無効化する場合は `SHARED_MEMORY_OBSIDIAN_AUTO=0` を設定します。

### Codex 既存記憶の移行

既存の `~/.codex/memories/`（`memory_summary.md`, `MEMORY.md`, `ad_hoc/notes/`, `skills/*/SKILL.md`, `rollout_summaries/`）を、元データを変更・削除せずに冪等インポートします。

```bash
python3 ~/.shared-memory/harness/cli.py migrate-codex
```

---

## 環境変数

| 変数名 | 既定値 | 説明 |
| :--- | :--- | :--- |
| `SHARED_MEMORY_HOME` | `~/.shared-memory` | 記憶ストアのルートディレクトリを変更します。 |
| `SHARED_MEMORY_OBSIDIAN_DIR` | macOS iCloud Obsidian パス | Obsidian ミラーの出力先ディレクトリを指定します。 |
| `SHARED_MEMORY_OBSIDIAN_AUTO` | `1` | `0` / `false` / `no` / `off` を指定すると Obsidian 自動同期を無効化します。 |
| `SHARED_MEMORY_OBSIDIAN_LANG` | `en` | Obsidian 向け `00_Home.md` / `Core_Brief.md` の言語（`en` または `ja`）。 |

---

## セキュリティとプライバシー

- **完全ローカル実行**: 外部サーバーへの通信は一切行いません。
- **多層防御としての自動マスク**: エントリ保存時およびログ出力時に主要なシークレットパターンを自動置換します。脅威モデルと脆弱性報告手順については [SECURITY.md](SECURITY.md) を参照してください。
- **記憶ストアの非公開維持**: 個人の `~/.shared-memory/` はパブリックリポジトリへ公開しないでください。

---

## 動作環境・開発・テスト

- **対応 OS**: macOS、Linux、Windows (WSL) ※ POSIX の `fcntl.flock` を使用するためネイティブ Windows は非対応です。
- **ランタイム**: Python 3.9+（SQLite FTS5 有効環境）
- **Git**: 任意（自動履歴管理のため推奨）

構文チェックおよびテストスイートの実行:

```bash
python3 -m py_compile harness/*.py install.py tests/*.py
python3 -m unittest discover -s tests -v
```

コントリビューションの手順については [CONTRIBUTING.md](CONTRIBUTING.md) を参照してください。

## ライセンス

[MIT License](LICENSE)
