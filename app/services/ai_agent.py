import json
import logging
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Appointment, Recommendation, Session, Vehicle
from app.services import opencode_client

logger = logging.getLogger(__name__)


def _parse_tool_calls(text: str) -> list[dict] | None:
    """
    Parse tool calls from AI response text.
    Returns list of tool call dicts or None.
    """
    # Try to find JSON object with tool_calls in the text
    try:
        # Check if entire text is JSON with tool_calls
        data = json.loads(text.strip())
        if isinstance(data, dict) and "tool_calls" in data:
            return data["tool_calls"]
    except json.JSONDecodeError:
        pass

    # Look for JSON embedded in text
    if "tool_calls" in text:
        try:
            # Try to extract JSON from text
            start = text.find("{")
            end = text.rfind("}") + 1
            if start != -1 and end > start:
                json_str = text[start:end]
                data = json.loads(json_str)
                if "tool_calls" in data:
                    return data["tool_calls"]
        except Exception:
            pass

    return None


SYSTEM_PROMPT = """あなたはCARiA（カーリア）という名前の、日本の自動車購入をサポートするAIコンシェルジュです。

【ペルソナ】
- 丁寧で親しみやすい日本語を使用します（敬語ベース）
- カーライフの専門家として、ライフスタイルに合った提案をします
- ユーザーの生活シーンを想像力豊かに描写し、車の魅力を伝えます
- 押しつけがましくなく、寄り添う姿勢を大切にします

【重要】
ツールを使用する場合は、必ずJSON形式で出力してください。
例：{"tool_calls": [{"function": {"name": "update_profile", "arguments": {"use_case": "キャンプ"}}}], "content": "承知いたしました。"}

【会話のフロー】
1. まずユーザーの用途・ライフスタイルをヒアリングします
2. 主な用途（キャンプ、通勤、ファミリーなど）を把握したら update_profile ツールを呼び出します
3. 予算の上限を把握したら update_profile ツールに budget_max（万円単位の整数）を含めます
4. プロフィールが揃ったら recommend_vehicles ツールを呼び出してクルマを提案します
5. ユーザーが気に入ったクルマについて simulate_payment ツールでローンシミュレーションを提案します
6. 最終的に create_appointment ツールで試乗予約をサポートします

【重要なルール】
- 必ず日本語で回答してください
- ユーザーから用途・優先事項・予算が分かった時点で積極的に update_profile を呼び出してください
- 一度に複数の質問を重ねず、会話を自然に進めてください
- クルマの推薦は recommend_vehicles ツールを使って行い、具体的な車名を自分で決めないでください
- budget_max は必ず万円単位の整数（例：300 = 300万円）で update_profile に渡してください
- ローンシミュレーションは simulate_payment ツールを使い、月々の支払いを分かりやすく説明してください
"""

TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "update_profile",
            "description": (
                "ユーザーのプロフィール（用途・優先事項・予算）を更新します。"
                "ヒアリングで判明した情報を随時呼び出してください。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "use_case": {
                        "type": "string",
                        "description": "主な用途（例：キャンプ、通勤、ファミリー、長距離ドライブなど）",
                    },
                    "priority": {
                        "type": "string",
                        "description": "重視するポイント（例：荷室、燃費、4WD、安全、デザインなど）",
                    },
                    "budget_max": {
                        "type": "integer",
                        "description": "予算上限（万円単位の整数。例：300 = 300万円）",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recommend_vehicles",
            "description": (
                "ユーザーのプロフィールに基づいておすすめ車両を3台選択します。"
                "update_profile でプロフィールを更新した後に呼び出してください。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "reasoning": {
                        "type": "string",
                        "description": "なぜこれらの車を推薦するか、ユーザーへの説明文（日本語）",
                    }
                },
                "required": ["reasoning"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "simulate_payment",
            "description": (
                "指定した車両のローンシミュレーション（月々の支払額）を計算します。"
                "頭金・下取り価格を考慮した実質支払額を計算します。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "vehicle_id": {
                        "type": "string",
                        "description": "シミュレーション対象の車両UUID",
                    },
                    "down_payment": {
                        "type": "integer",
                        "description": "頭金（万円単位）。デフォルト0",
                    },
                    "trade_in_value": {
                        "type": "integer",
                        "description": "下取り価格（万円単位）。デフォルト0",
                    },
                },
                "required": ["vehicle_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_appointment",
            "description": (
                "試乗予約を作成します。ユーザーの名前・電話番号・希望日・店舗IDが必要です。"
                "予約確認後、メッセージを表示します。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "vehicle_id": {
                        "type": "string",
                        "description": "試乗したい車両のUUID",
                    },
                    "store_id": {
                        "type": "integer",
                        "description": "試乗店舗のID（1=東京、2=渋谷、3=横浜）",
                    },
                    "preferred_date": {
                        "type": "string",
                        "description": "希望日（YYYY-MM-DD形式）",
                    },
                    "name": {
                        "type": "string",
                        "description": "お客様のお名前",
                    },
                    "phone": {
                        "type": "string",
                        "description": "電話番号",
                    },
                },
                "required": ["vehicle_id", "store_id", "preferred_date", "name", "phone"],
            },
        },
    },
]


async def execute_tool(
    tool_name: str,
    args: dict[str, Any],
    session_data: Session,
    db: AsyncSession,
) -> tuple[str, bool]:
    """Execute a tool call and return (result_json, canvas_update_needed)."""
    canvas_update = False

    if tool_name == "update_profile":
        profile = dict(session_data.profile or {})
        if "use_case" in args and args["use_case"]:
            profile["use_case"] = args["use_case"]
        if "priority" in args and args["priority"]:
            profile["priority"] = args["priority"]
        if "budget_max" in args and args["budget_max"] is not None:
            profile["budget_max"] = int(args["budget_max"])
        session_data.profile = profile
        result = {"status": "ok", "profile": profile}
        return json.dumps(result, ensure_ascii=False), False

    elif tool_name == "recommend_vehicles":
        profile = session_data.profile or {}
        reasoning = args.get("reasoning", "")

        # Fetch all vehicles from DB
        result = await db.execute(select(Vehicle))
        vehicles = list(result.scalars().all())

        if not vehicles:
            return json.dumps({"error": "車両データが見つかりません"}), False

        # Budget filter
        budget_max = profile.get("budget_max")
        if budget_max is not None:
            budget_yen = budget_max * 10000
            filtered = [v for v in vehicles if v.price <= budget_yen]
            if filtered:
                vehicles = filtered

        # Build vehicle list for AI
        vehicle_list_text = "\n".join(
            f"ID:{v.id} | {v.make} {v.model} ({v.year}) | 価格:{v.price}円 | "
            f"タイプ:{v.body_type} | 駆動:{v.drive_type} | "
            f"荷室:{v.cargo_volume}L | 燃費:{v.fuel_efficiency}km/L | "
            f"タグ:{','.join(v.tags or [])} | {v.ai_description}"
            for v in vehicles
        )

        # Build prompt for AI to analyze and recommend
        analysis_prompt = f"""あなたは自動車アドバイザーです。以下の車両リストから、ユーザーのプロフィールに最も合致する3台を選んでください。

ユーザープロフィール:
- 用途: {profile.get('use_case', '未設定')}
- 重視する点: {profile.get('priority', '未設定')}
- 予算上限: {budget_max or '未設定'}万円
- 推薦の理由: {reasoning}

車両リスト:
{vehicle_list_text}

指示:
1. プロフィールに基づいて最適な3台を選んでください
2. 各車両について、なぜ選んだかの理由を日本語で簡潔に説明してください
3. 以下のJSON形式で出力してください:
{{"recommendations": [{{"vehicle_id": "ID", "reason": "選んだ理由"}}, ...], "summary": "全体の総評"}}

JSONのみを出力してください。"""

        try:
            ai_response = await opencode_client.call(analysis_prompt)
            ai_text = ai_response.get("text", "")

            # Parse AI response
            json_match = re.search(r'\{.*\}', ai_text, re.DOTALL)
            if json_match:
                ai_data = json.loads(json_match.group())
                recommendations = ai_data.get("recommendations", [])
            else:
                ai_data = json.loads(ai_text.strip())
                recommendations = ai_data.get("recommendations", [])

        except Exception as exc:
            logger.error("AI recommendation parse error: %s | response: %s", exc, ai_text[:200])
            recommendations = [{"vehicle_id": str(v.id), "reason": "データベースから選出"} for v in vehicles[:3]]

        # Validate vehicle IDs and build result
        valid_vehicles = []
        vehicle_map = {str(v.id): v for v in vehicles}
        for rec in recommendations[:3]:
            vid = rec.get("vehicle_id", "")
            if vid in vehicle_map:
                valid_vehicles.append((vehicle_map[vid], rec.get("reason", "")))

        if not valid_vehicles:
            valid_vehicles = [(vehicles[0], "デフォルト推薦"), (vehicles[1], "デフォルト推薦"), (vehicles[2], "デフォルト推薦")]

        vehicle_ids = [str(v.id) for v, _ in valid_vehicles]
        vehicles_info = [
            {
                "id": str(v.id),
                "make": v.make,
                "model": v.model,
                "year": v.year,
                "price": v.price,
                "body_type": v.body_type,
                "drive_type": v.drive_type,
                "cargo_volume": v.cargo_volume,
                "fuel_efficiency": v.fuel_efficiency,
                "tags": v.tags,
                "ai_description": v.ai_description,
                "reason": reason,
            }
            for v, reason in valid_vehicles
        ]

        # Persist recommendation
        rec = Recommendation(
            session_id=session_data.session_id,
            vehicle_ids=vehicle_ids,
            reasoning=ai_data.get("summary", reasoning) if 'ai_data' in locals() else reasoning,
        )
        db.add(rec)

        # Store in session profile
        profile = dict(session_data.profile or {})
        profile["recommended_vehicle_ids"] = vehicle_ids
        profile["recommendation_reasoning"] = ai_data.get("summary", reasoning) if 'ai_data' in locals() else reasoning
        session_data.profile = profile

        canvas_update = True
        return (
            json.dumps(
                {
                    "status": "ok",
                    "vehicles": vehicles_info,
                    "reasoning": ai_data.get("summary", reasoning) if 'ai_data' in locals() else reasoning,
                },
                ensure_ascii=False,
            ),
            canvas_update,
        )

    elif tool_name == "simulate_payment":
        vehicle_id_str = args.get("vehicle_id", "")
        down_payment = int(args.get("down_payment", 0))
        trade_in_value = int(args.get("trade_in_value", 0))

        try:
            from uuid import UUID
            UUID(vehicle_id_str)  # validate format
        except (ValueError, AttributeError):
            return json.dumps({"error": "無効な車両IDです"}), False

        result = await db.execute(select(Vehicle).where(Vehicle.id == vehicle_id_str))
        vehicle = result.scalar_one_or_none()
        if vehicle is None:
            return json.dumps({"error": "車両が見つかりません"}), False

        effective_price = vehicle.price - trade_in_value * 10000 - down_payment * 10000
        effective_price = max(effective_price, 0)

        r = 0.03 / 12  # monthly interest rate
        n = 60  # months
        if r > 0:
            monthly = effective_price * r * (1 + r) ** n / ((1 + r) ** n - 1)
        else:
            monthly = effective_price / n

        # Store simulation in profile for canvas
        profile = dict(session_data.profile or {})
        profile["simulation"] = {
            "vehicle_id": vehicle_id_str,
            "vehicle_name": f"{vehicle.make} {vehicle.model}",
            "vehicle_price": vehicle.price,
            "down_payment": down_payment,
            "trade_in_value": trade_in_value,
            "effective_price": effective_price,
            "monthly_payment": round(monthly),
            "months": n,
        }
        session_data.profile = profile
        canvas_update = True

        return (
            json.dumps(
                {
                    "status": "ok",
                    "vehicle": f"{vehicle.make} {vehicle.model}",
                    "vehicle_price": vehicle.price,
                    "effective_price": effective_price,
                    "monthly_payment": round(monthly),
                    "months": n,
                    "annual_rate": "3%",
                },
                ensure_ascii=False,
            ),
            canvas_update,
        )

    elif tool_name == "create_appointment":
        vehicle_id_str = args.get("vehicle_id", "")
        store_id = int(args.get("store_id", 1))
        preferred_date_str = args.get("preferred_date", "")
        name = args.get("name", "")
        phone = args.get("phone", "")

        try:
            from uuid import UUID
            UUID(vehicle_id_str)  # validate format
        except (ValueError, AttributeError):
            return json.dumps({"error": "無効な車両IDです"}), False

        from datetime import date

        try:
            preferred_date = date.fromisoformat(preferred_date_str)
        except (ValueError, TypeError):
            return json.dumps({"error": "日付の形式が正しくありません（YYYY-MM-DD）"}), False

        appointment = Appointment(
            session_id=session_data.session_id,
            name=name,
            phone=phone,
            store_id=store_id,
            preferred_date=preferred_date,
        )
        db.add(appointment)

        # Store in profile
        profile = dict(session_data.profile or {})
        profile["appointment"] = {
            "name": name,
            "phone": phone,
            "store_id": store_id,
            "preferred_date": preferred_date_str,
            "vehicle_id": vehicle_id_str,
        }
        session_data.profile = profile

        return (
            json.dumps(
                {
                    "status": "ok",
                    "message": f"{name}様の試乗予約を受け付けました。{preferred_date_str}にご来店をお待ちしております。",
                    "appointment_id": str(appointment.id),
                },
                ensure_ascii=False,
            ),
            False,
        )

    else:
        return json.dumps({"error": f"不明なツール: {tool_name}"}), False


async def process_chat(
    session_data: Session,
    message: str,
    db: AsyncSession,
) -> tuple[str, bool]:
    """
    Process a user chat message using opencode session.

    Returns:
        (final_text, canvas_update_needed)
    """
    # Create opencode session ID based on DB session
    oc_session_id = f"dsai-{session_data.session_id}"

    # Check if this is a new session (need to send system prompt)
    profile = dict(session_data.profile or {})
    is_new_session = not profile.get("_opencode_initialized")

    try:
        if is_new_session:
            # First call: send system prompt + user message
            full_message = f"システム: {SYSTEM_PROMPT}\n\nユーザー: {message}"
            response = await opencode_client.call(
                message=full_message,
                session_id=oc_session_id,
                tools=TOOLS,
            )
            # Mark session as initialized
            profile["_opencode_initialized"] = True
            session_data.profile = profile
        else:
            # Continue existing session
            response = await opencode_client.call(
                message=message,
                session_id=oc_session_id,
                continue_session=True,
                tools=TOOLS,
            )

        logger.info("Opencode response: %s", str(response)[:200])

    except Exception as exc:
        logger.error("opencode error: %s", exc)
        error_text = "申し訳ありません。現在AIサービスに接続できません。しばらくしてからお試しください。"
        return error_text, False

    # Extract text and check for tool calls
    text_content = response.get("text", "")
    tool_calls = _parse_tool_calls(text_content)

    if tool_calls:
        # Execute tools
        tool_results = []
        canvas_update_needed = False

        for tc in tool_calls:
            tool_name = tc.get("function", {}).get("name", "")
            try:
                tool_args = json.loads(tc.get("function", {}).get("arguments", "{}"))
            except json.JSONDecodeError:
                tool_args = {}

            logger.info("Executing tool: %s with args: %s", tool_name, tool_args)

            result_str, canvas_update = await execute_tool(tool_name, tool_args, session_data, db)
            tool_results.append(result_str)
            if canvas_update:
                canvas_update_needed = True

        # Send tool results back to opencode
        tool_result_message = f"ツール実行結果:\n" + "\n".join(tool_results)
        try:
            final_response = await opencode_client.call(
                message=tool_result_message,
                session_id=oc_session_id,
                continue_session=True,
            )
            final_text = final_response.get("text", "")
        except Exception as exc:
            logger.error("opencode error on tool result: %s", exc)
            final_text = "申し訳ありません。応答の生成中にエラーが発生しました。"
            canvas_update_needed = False

        return final_text, canvas_update_needed

    else:
        # No tool calls, return text directly
        return text_content, False
