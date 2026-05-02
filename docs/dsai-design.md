# プロトタイプ実装のための詳細設計書

## 概要
**「Agent-Driven UI」による新車購入コンシェルジュ**  
ユーザーは匿名でAIと対話。ライフスタイルを聞かれ、おすすめ車種を提案され、シミュレーション→試乗予約（店舗へコンテキスト引き継ぎ）。

---

## 1. 技術スタック（MVP）

| 層 | 技術 |
|---|---|
| フロントエンド | HTML5 + HTMX + Tailwind CSS + DaisyUI |
| バックエンド | Python (FastAPI) または Node.js (Express) → **FastAPI推奨**（AI連携しやすい） |
| AIエージェント | OpenAI API (GPT-4o-mini または GPT-4o) + Function Calling |
| データベース | PostgreSQL (リレーショナル) + pgvector（ベクトル検索は任意） |
| セッション管理 | サーバーサイドセッション（UUIDベース、ゲストID） |
| 車両DB | CSV/JSON を postgres にシード（約50〜100台でMVP） |
| シミュレーション | サーバーサイド計算（ローン簡易計算 + 下取り概算） |
| 店舗連携 | 予約時にメール送信 + スタッフ用簡易ダッシュボード（任意） |

---

## 2. データモデル（主要テーブル）

### vehicles
| column | type | description |
|--------|------|-------------|
| id | uuid PK | |
| make | varchar | メーカー |
| model | varchar | モデル名 |
| year | int | |
| price | int | 本体価格（円） |
| body_type | varchar | SUV/セダン/ミニバン etc |
| drive_type | varchar | 4WD/2WD |
| cargo_volume | int | 荷室容量（L） |
| fuel_efficiency | float | 燃費（km/L） |
| tags | text[] | ['キャンプ', '街乗り', 'ファミリー', '高級感'] |
| ai_description | text | AIプロモーション用の自然文（200文字以内） |
| image_url | varchar | サムネイル画像URL |

### sessions
| column | type |
|--------|------|
| session_id | uuid PK |
| created_at | timestamp |
| last_activity | timestamp |
| profile | jsonb | { "lifestyle": "キャンプ", "budget": 400, "use_case": ... } など推論結果 |
| conversation_history | jsonb | [{"role":"user","content":"..."}, ...] |

### recommendations (cache)
| column | type |
|--------|------|
| id | uuid |
| session_id | uuid FK |
| vehicle_ids | uuid[] | おすすめ3台 |
| reasoning | text | ユーザーに表示する推奨理由 |
| created_at | timestamp |

### appointments
| column | type |
|--------|------|
| id | uuid |
| session_id | uuid |
| name | varchar | 予約時に入力 |
| phone | varchar | |
| store_id | int | |
| datetime | timestamp |
| context_summary | text | これまでの会話要約（スタッフ向け） |

### stores (簡易)
| id | name | address | lat/lng |

---

## 3. AIエージェント設計（Function Callingベース）

### 役割
- ユーザーとの対話を管理
- ライフスタイル情報を抽出 → プロファイル更新
- 適切なタイミングで車両検索・推薦を実行

### システムプロンプト（例）
```text
あなたは自動車販売のAIコンシェルジュ「CARiA」です。
以下のポリシーに従って会話してください。

1. 最初は「どのようなライフスタイルですか？」とオープンに質問。
2. ユーザーの発言から以下の情報を抽出・推論し、毎回 function `update_profile` を呼び出して記録してください。
   - 使用シーン（キャンプ/通勤/家族送迎/レジャー）
   - 重視する点（荷室/燃費/4WD/デザイン/価格）
   - 予算感（「400万円くらい」→ 上限を推定）
3. 情報が3つ以上集まったら、function `recommend_vehicles` を呼び出してください。
4. 推薦結果をユーザーに魅力的な説明付きで提示します。
5. シミュレーション希望があれば function `simulate_payment` を呼び出せます。
6. 試乗予約に進む場合は function `create_appointment` を呼び出してください。
7. 常に匿名を尊重し、個人情報は予約時以外求めないでください。
```

### 定義する関数（FastAPI側で実装）

#### update_profile
```json
{
  "name": "update_profile",
  "description": "ユーザーのライフスタイルや要望を更新する",
  "parameters": {
    "type": "object",
    "properties": {
      "use_case": { "type": "string", "enum": ["キャンプ", "通勤", "ファミリー", "レジャー", "その他"] },
      "priority": { "type": "string", "enum": ["荷室", "燃費", "4WD", "デザイン", "価格"] },
      "budget_max": { "type": "integer", "description": "万円単位（例: 500）" }
    }
  }
}
```

#### recommend_vehicles
```json
{
  "name": "recommend_vehicles",
  "description": "現在のプロファイルに基づき車両を推薦する",
  "parameters": { "type": "object", "properties": {} }
}
```
→ サーバー側でプロファイルと車両DBを照合し、上位3台を返す。

#### simulate_payment
```json
{
  "name": "simulate_payment",
  "description": "ローン・下取り概算をシミュレーション",
  "parameters": {
    "type": "object",
    "properties": {
      "vehicle_id": { "type": "string" },
      "down_payment": { "type": "integer", "description": "頭金（万円）" },
      "trade_in_value": { "type": "integer", "description": "下取り概算（万円）" }
    }
  }
}
```

#### create_appointment
```json
{
  "name": "create_appointment",
  "description": "試乗予約を作成する（この時初めて名前・電話番号を聞く）",
  "parameters": {
    "type": "object",
    "properties": {
      "vehicle_id": { "type": "string" },
      "store_id": { "type": "integer" },
      "preferred_date": { "type": "string", "format": "date" }
    }
  }
}
```

---

## 4. バックエンドAPI設計（FastAPI）

| エンドポイント | メソッド | 説明 |
|----------------|----------|------|
| `/` | GET | トップページ（セッション自動発行） |
| `/api/chat` | POST | メッセージ送信。セッションID（Cookie）で識別。AI応答 + ツール呼び出し結果をHTML断片で返す。 |
| `/api/session/init` | GET | 新規セッション作成（ゲストID発行） |
| `/api/simulate` | POST | ローン計算（直接呼び出しも可） |
| `/api/vehicles` | GET | 全車両一覧（HTMXで動的表示） |
| `/api/recommendations/{session_id}` | GET | 現在のおすすめ車両取得 |
| `/api/appointment` | POST | 予約確定 |
| `/api/render/canvas` | GET | メインキャンバスHTML断片（HTMX用） |
| `/health` | GET | ヘルスチェック（`{"status":"ok"}`） |
| `/staff` | GET | スタッフ用予約一覧ページ |

### `/api/chat` の処理フロー
1. リクエスト: `{ "message": "キャンプによく行くんだ" }` + `session_id`
2. DBから `conversation_history` + `profile` 取得
3. OpenAI APIに履歴 + 最新メッセージ + 関数定義を送信
4. レスポンスに `function_call` があれば実行（DB更新 or 車両検索 or 計算）
5. 実行結果を会話履歴に追加
6. 最終的なアシスタントのテキスト応答をフロントに返却（+ 関数呼び出しによる副作用に応じて `ui_update` 指示用のフラグ）

**ポイント**: HTMXでは通常HTML断片を返すが、チャットではJSONを返し、フロント側でメッセージを追加＋必要に応じてメインキャンバスをHTMXでリロードする方式がシンプル。

---

## 5. フロントエンド設計（HTMX + Tailwind + DaisyUI）

### ページ構成
1画面のみ。以下の3つの部分で構成。

#### ① メインキャンバス（動的）
- 初期状態: ウェルカム＋「AIに相談する」ボタン
- AIがおすすめを表示した時: 車両カード（3枚）＋「全車両一覧を見る」ボタン
- シミュレーション時: 見積もり表
- 予約時: 日時・店舗選択フォーム

#### ② 常駐AIチャットパネル（右下）
- DaisyUIの「アーティクル」風チャットUI
- ユーザーの発言を上に、AIの応答を下に表示
- テキスト入力欄と送信ボタン
- スクロールで過去会話参照

#### ③ ヘッダー
- セッション情報（匿名アイコン）
- 「最初からやり直す」ボタン

### HTMXの主要な使い方

```html
<!-- メインキャンバス：コンテキストに応じて差し替え -->
<div id="main-canvas" hx-get="/api/render/canvas" hx-trigger="load, refreshCanvas from:body" hx-swap="innerHTML">
  読み込み中...
</div>

<!-- チャットパネル -->
<div id="chat-container" class="fixed bottom-4 right-4 w-96">
  <div id="chat-messages" class="...">...</div>
  <form hx-post="/api/chat" hx-target="#chat-messages" hx-swap="beforeend" hx-on::after-request="this.reset()">
    <input type="text" name="message" class="input input-bordered w-full" placeholder="メッセージを入力...">
  </form>
</div>
```

**Tip**: `/api/chat` のレスポンスは以下のHTML断片とし、チャット領域に追加。同時に `HX-Trigger` ヘッダで `refreshCanvas` イベントを発火させてメイン画面を更新。

```javascript
// FastAPI側で
return {
    "chat_html": "<div>AI: おすすめは〜</div>",
    "trigger_refresh": true
}
// 実際にはHTMXのレスポンスとして、以下のような形式？ → 代わりにHX-Triggerヘッダを使用
response.headers["HX-Trigger"] = "refreshCanvas"
```

---

## 6. レコメンデーションエンジン（簡易版MVP）

アルゴリズムはルールベース＋重み付け。将来ベクトルに拡張可能。

### プロファイルからクエリ生成
例:
- キャンプ → `drive_type='4WD' AND cargo_volume > 400`
- ファミリー → `body_type='ミニバン' OR cargo_volume > 500`
- 通勤 → `fuel_efficiency > 15 AND price < 300`

優先度に応じてスコアリング:
```sql
SELECT *, 
  (CASE WHEN drive_type='4WD' AND 'キャンプ'=ANY(profile_tags) THEN 10 ELSE 0 END) +
  (CASE WHEN price <= (profile_budget_max * 10000) THEN 5 ELSE 0 END) AS score
FROM vehicles
ORDER BY score DESC LIMIT 3;
```

### 推論理由生成
テンプレート:
- 「あなたの『キャンプ』というライフスタイルに合わせて、4WDで広い荷室の○○を選びました。」
- 「予算400万円以内で、燃費の良い××はいかがですか？」

---

## 7. ユーザーフロー（実装順）

### Step 0: セッション開始
- `GET /` → 新規セッション作成、Cookieに `session_id` 設定
- main-canvas にウェルカム表示
- AIから「どんなライフスタイルですか？」と最初のメッセージをチャットに自動投稿（サーバーサイドで初期メッセージ生成）

### Step 1: プロファイリング（対話1〜3往復）
- ユーザー: 「キャンプに使いたい」
- AI: `update_profile` 呼び出し → DB保存
- AI: 「予算はどのくらいですか？」

### Step 2: おすすめ提示
- プロファイルが十分になったら `recommend_vehicles` 実行
- メインキャンバスに車両カード3枚を表示（HTMXでレンダリング）
- チャットに「3台おすすめします」と表示

### Step 3: 詳細確認・シミュレーション
- ユーザーがカード内の「シミュレーション」ボタン → メインキャンバスにローン計算フォーム
- 計算結果を表示（月々支払いなど）
- AIが「気に入りましたか？試乗予約に進みますか？」

### Step 4: 試乗予約
- ユーザー同意 → AIが `create_appointment` 呼び出し
- 関数内で店舗リスト取得（最寄りを推測簡易的に）
- ユーザーに名前・電話番号・希望日時を聞く（この時会話中で収集）
- 予約確定後、店舗にメール + スタッフダッシュボードに表示

---

## 8. 実装フェーズ計画（MVP: 2週間想定）

### Phase 1: セットアップ（2日）
- FastAPIプロジェクト作成、PostgreSQL起動（Docker）
- 車両サンプルデータ投入（人気車種20〜30台で良い）
- セッション管理（Cookie、DB）

### Phase 2: AIチャットバックエンド（3日）
- OpenAI API接続
- Function Callingの各関数を実装（ダミーの推薦ロジックで動作確認）
- `/api/chat` エンドポイント完成

### Phase 3: フロント基盤（3日）
- Tailwind + DaisyUI レイアウト
- HTMXによるチャットメッセージ表示
- メインキャンバスの動的切り替え（車両カード、シミュレータ)

### Phase 4: レコメンデーション＋シミュレーター（3日）
- 車両DBに対する重み付け検索実装
- ローン計算ロジック（簡易: 金利3%、60回）
- メインキャンバスの各UI部品

### Phase 5: 予約フロー＋店舗連携（2日）
- 予約API
- メール送信（SMTP）
- スタッフ参照用簡易ページ（予約一覧）

### Phase 6: テスト・微調整（1日）
- エッジケース対応（情報不足時の推薦拒否など）
- レスポンシブデザイン確認

---

## 9. 開発上の注意事項

### スクロール検知による先回りサポート（拡張機能）
- MVPでは実装不要だが、後から追加する場合:  
  `Intersection Observer` + `setTimeout` で、ユーザーが長い車両リストを見て止まったら「この車両について詳しく説明しましょうか？」とチャットから声かけ。

### 過剰介入を防ぐ
- チャットパネルに「AIアシスト一時停止」ボタンをつける（DaisyUIトグル）

### コンテキスト引き継ぎの店舗連携
- 予約時に `context_summary` を AI が自動生成（例: 「キャンプ目的、予算400万円、オススメ車両はアウトランダー」）
- スタッフダッシュボードで確認可能。

---

## 10. デプロイ（MVP）

### パス処理の仕組み
- Caddyが `handle_path /dsai*` で `/dsai` プレフィックスを**剥いで**ポート8002に転送。
- FastAPIの `root_path="/dsai"` で、アプリ自身が `/dsai` にマウントされていることを認識（Swagger URLやリダイレクト生成に使用）。
- Jinja2テンプレート内の全HTMX属性は `{{ base_path }}/api/...` 形式を使用（`base_path` は `APP_BASE_PATH=/dsai` からグローバル注入）。ブラウザは `/dsai/api/chat` でリクエストし、Caddyが正しくルーティングする。

### 依存関係の注意
- `pydantic-settings` (`pydantic_settings.BaseSettings` に必要) を `requirements.txt` に含めること。
- SQLite開発環境: `aiosqlite` パッケージ、`DATABASE_URL=sqlite+aiosqlite:///...`
- PostgreSQL本番環境: `asyncpg` パッケージ、`DATABASE_URL=postgresql+asyncpg://...`

### データモデルの注意
- UUID列は `String(36)` + `default=lambda: str(uuid.uuid4())` で実装（SQLite互換）。
- 配列列（`tags`, `vehicle_ids`）は `JSON` 型で実装（PostgreSQL `ARRAY` 型の代わり）。

### 起動コマンド
```bash
# 開発
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8002 --reload

# 本番（systemd経由）
sudo systemctl start dsai
sudo systemctl enable dsai
```

### 環境変数（`.env`）
```
OPENAI_API_KEY=sk-...
DATABASE_URL=sqlite+aiosqlite:////home/ubuntu/ws/dsai/dsai.db
APP_BASE_PATH=/dsai
SECRET_KEY=change-me-in-production
```

### Caddyfile 設定
```
handle_path /dsai* {
    reverse_proxy localhost:8002
}
```
> **注意**: `handle`（プレフィックス保持）ではなく `handle_path`（プレフィックス除去）を使用。FastAPIの `root_path="/dsai"` と組み合わせることで整合性が保たれる。

### プロジェクト構成
```
/home/ubuntu/ws/dsai/
├── docs/dsai-design.md
├── app/
│   ├── main.py
│   ├── config.py
│   ├── database.py
│   ├── models.py
│   ├── schemas.py
│   ├── routers/
│   │   ├── chat.py
│   │   ├── vehicles.py
│   │   ├── sessions.py
│   │   ├── simulation.py
│   │   └── appointments.py
│   ├── services/
│   │   ├── ai_agent.py
│   │   └── recommendation.py
│   └── templates/
│       ├── base.html
│       ├── index.html
│       └── partials/
├── seeds/vehicles.json
├── requirements.txt
└── .env.example
```

---

## すぐに始めるためのサンプルコード（抜粋）

### FastAPIの `/api/chat` ハンドラ例

> **注意**: OpenAI SDK v1.x以降は `tools`/`tool_choice` を使用する（旧 `functions`/`function_call` は非推奨）。

```python
@router.post("/chat")
async def chat(request: ChatRequest, session_id: str = Cookie(None)):
    session = get_session(session_id)
    session.history.append({"role": "user", "content": request.message})
    
    # OpenAI呼び出し（SDK v1.x以降の書き方）
    response = await openai_client.chat.completions.create(
        model="gpt-4o-mini",
        messages=build_messages(session.history, system_prompt),
        tools=TOOLS,          # functions → tools
        tool_choice="auto"    # function_call → tool_choice
    )
    assistant_msg = response.choices[0].message
    session.history.append(assistant_msg.model_dump())
    
    # ツール呼び出し処理
    if assistant_msg.tool_calls:
        for tool_call in assistant_msg.tool_calls:
            func_name = tool_call.function.name
            args = json.loads(tool_call.function.arguments)
            func_result = await execute_function(func_name, args, session)
            session.history.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": json.dumps(func_result)
            })
        # ツール結果を渡して再度OpenAI呼び出し
        final_response = await openai_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=build_messages(session.history, system_prompt),
        )
        final_msg = final_response.choices[0].message
        session.history.append(final_msg.model_dump())
    else:
        final_msg = assistant_msg
    
    save_session(session)
    chat_html = render_chat_message(final_msg.content)
    return HTMLResponse(content=chat_html, headers={"HX-Trigger": "refreshCanvas"})
```

### 車両カードのテンプレート（Jinja2）
```jinja
<div class="card w-96 bg-base-100 shadow-xl">
  <figure><img src="{{ vehicle.image_url }}" alt="{{ vehicle.model }}"/></figure>
  <div class="card-body">
    <h2 class="card-title">{{ vehicle.make }} {{ vehicle.model }}</h2>
    <p>{{ vehicle.ai_description }}</p>
    <div class="card-actions justify-end">
      <button class="btn btn-primary" hx-post="/api/simulate" hx-vals='{"vehicle_id":"{{ vehicle.id }}"}'
              hx-target="#main-canvas">シミュレーション</button>
    </div>
  </div>
</div>
```

---

## 結論

この詳細設計に沿えば、**2週間でプロトタイプ**を構築可能です。  
特にHTMX＋関数呼び出しの組み合わせは、フロントエンドの複雑さを抑えながら高度なAgent-Driven UIを実現できます。

次のステップとしては、実際にリポジトリを作成し、Phase 1からコードを書き始めることをお勧めします。必要であれば、特定のモジュール（例: レコメンデーションロジックやチャット履歴管理）の実装コードをさらに詳細に提供できます。