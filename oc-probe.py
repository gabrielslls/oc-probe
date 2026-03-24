#!/usr/bin/env python3
"""
Multi-Platform Model Tester - Zero Configuration
"""

import json
import time
import sys
import os
from pathlib import Path
import urllib.request
import urllib.error
import ssl


class Colors:
    GREEN = "\033[92m"
    RED = "\033[91m"
    YELLOW = "\033[93m"
    BLUE = "\033[94m"
    CYAN = "\033[96m"
    MAGENTA = "\033[95m"
    RESET = "\033[0m"
    BOLD = "\033[1m"


def color_print(text, color="", bold=False):
    prefix = Colors.BOLD if bold else ""
    print(f"{prefix}{color}{text}{Colors.RESET}", flush=True)


def resolve_env_var(value):
    if isinstance(value, str) and value.startswith("{env:") and value.endswith("}"):
        env_var = value[5:-1]
        return os.environ.get(env_var)
    return value


def load_config_from_file():
    custom_path = os.environ.get("OC_PROBE_CONFIG")
    if custom_path:
        config_path = Path(custom_path)
    else:
        config_path = Path.home() / ".config" / "opencode" / "opencode.json"
    if not config_path.exists():
        color_print(f"  ❌ 配置文件不存在: {config_path}", Colors.RED)
        return None
    try:
        with open(config_path, "r") as f:
            config = json.load(f)

        def resolve_config(obj):
            if isinstance(obj, dict):
                return {k: resolve_config(v) for k, v in obj.items()}
            elif isinstance(obj, list):
                return [resolve_config(item) for item in obj]
            return resolve_env_var(obj)

        return resolve_config(config)
    except Exception as e:
        color_print(f"  ⚠️  读取配置文件失败: {e}", Colors.YELLOW)
        return None


def load_all_providers():
    full_config = load_config_from_file()
    if not full_config:
        color_print("  💡 请确认 ~/.config/opencode/opencode.json 存在", Colors.YELLOW)
        color_print("  💡 或通过 OC_PROBE_CONFIG 环境变量指定路径", Colors.YELLOW)
        sys.exit(1)

    providers = full_config.get("provider", {})
    provider_configs = []

    for provider_name, provider in providers.items():
        if not isinstance(provider, dict):
            continue
        options = provider.get("options", {})
        api_key = options.get("apiKey")
        base_url = options.get("baseURL")
        models = provider.get("models", {})

        if not api_key or not base_url:
            continue

        model_list = []
        for model_key, model_info in models.items():
            if isinstance(model_info, dict):
                display_name = model_info.get("name", model_key)
            else:
                display_name = model_key
            model_list.append({"key": model_key, "name": display_name})

        if model_list:
            provider_configs.append(
                {
                    "name": provider_name,
                    "api_key": api_key,
                    "base_url": base_url.rstrip("/"),
                    "models": model_list,
                }
            )

    return provider_configs


def test_model(model_name, config, thinking_mode=None):
    timeout = 180
    test_prompt = "请用3句话简单介绍一下你自己。"

    url = config["base_url"]
    if not url.endswith("/chat/completions"):
        url = url.rstrip("/") + "/chat/completions"

    start_time = time.time()

    request_body = {
        "model": model_name,
        "messages": [{"role": "user", "content": test_prompt}],
        "max_tokens": 2048,
    }

    if thinking_mode == "enabled":
        request_body["thinking"] = {"type": "enabled"}
    elif thinking_mode == "disabled":
        request_body["thinking"] = {"type": "disabled"}
    # No thinking_mode: don't add the field (use server default)

    # Print thinking mode for each request
    if thinking_mode == "enabled":
        color_print("   🧠 Thinking模式: 启用", Colors.CYAN)
    elif thinking_mode == "disabled":
        color_print("   🧠 Thinking模式: 禁用", Colors.CYAN)
    else:
        color_print("   🧠 Thinking模式: 使用服务端默认", Colors.CYAN)

    color_print("   ⏳ 发送请求...", Colors.YELLOW)

    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(request_body).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {config['api_key']}",
                "Content-Type": "application/json",
            },
            method="POST",
        )

        ctx = ssl.create_default_context()

        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as response:
            response_data = response.read().decode("utf-8")
            response_time = (time.time() - start_time) * 1000

            data = json.loads(response_data)

            if "choices" in data and len(data["choices"]) > 0:
                message = data["choices"][0]["message"]
                has_reasoning = "reasoning" in message and message["reasoning"]
                content = (
                    message.get("content", "") or message.get("reasoning", "")[:100]
                )
                usage = data.get("usage", {})

                return {
                    "success": True,
                    "model": model_name,
                    "response_time": response_time,
                    "tokens": {
                        "prompt": usage.get("prompt_tokens", 0),
                        "completion": usage.get("completion_tokens", 0),
                        "total": usage.get("total_tokens", 0),
                    },
                    "content": content,
                    "has_reasoning": has_reasoning,
                }
            elif "error" in data:
                return {
                    "success": False,
                    "model": model_name,
                    "error": data["error"].get("message", "Unknown error"),
                }
            else:
                return {
                    "success": False,
                    "model": model_name,
                    "error": "响应格式不符合预期",
                }

    except urllib.error.HTTPError as e:
        error_msg = e.read().decode("utf-8") if e.fp else str(e)
        return {
            "success": False,
            "model": model_name,
            "error": f"HTTP {e.code}: {error_msg[:100]}",
        }
    except urllib.error.URLError as e:
        return {"success": False, "model": model_name, "error": str(e.reason)}
    except TimeoutError:
        return {
            "success": False,
            "model": model_name,
            "error": f"请求超时（{timeout}秒）",
        }
    except Exception as e:
        return {"success": False, "model": model_name, "error": str(e)[:100]}


def format_response_time(ms):
    if ms < 1000:
        return f"{ms:.0f}ms"
    return f"{ms / 1000:.2f}s"


def format_tokens(tokens):
    if tokens["total"] == 0:
        return "N/A"
    return f"{tokens['prompt']}→{tokens['completion']} ({tokens['total']})"


def main():
    # Parse command-line arguments for thinking mode
    thinking_mode = None
    if len(sys.argv) > 1:
        if sys.argv[1] == "think":
            thinking_mode = "enabled"
        elif sys.argv[1] == "nothink":
            thinking_mode = "disabled"
        elif sys.argv[1] in ["-h", "--help", "help"]:
            color_print("\n  🚀 多平台模型测速工具", Colors.CYAN, bold=True)
            color_print("\n  用法:", Colors.BLUE)
            color_print(f"    {sys.argv[0]} [think|nothink|help]", Colors.CYAN)
            color_print("\n  参数:", Colors.BLUE)
            color_print(
                "    think    - 启用 thinking 模式 (添加 thinking: {type: enabled})",
                Colors.CYAN,
            )
            color_print(
                "    nothink  - 禁用 thinking 模式 (添加 thinking: {type: disabled})",
                Colors.CYAN,
            )
            color_print("    help/-h  - 显示帮助信息", Colors.CYAN)
            color_print("    (空)     - 默认模式，不添加 thinking 字段", Colors.CYAN)
            color_print("")
            sys.exit(0)

    color_print("\n" + "=" * 70, Colors.CYAN, bold=True)
    color_print("  🚀 多平台模型测速工具", Colors.CYAN, bold=True)
    color_print("=" * 70, Colors.CYAN)

    color_print("\n📋 加载配置...", Colors.BLUE)
    providers = load_all_providers()

    if not providers:
        color_print("  ❌ 未找到可用的 provider（需要 apiKey 和 baseURL）", Colors.RED)
        sys.exit(1)

    total_models = sum(len(p["models"]) for p in providers)
    if total_models == 0:
        color_print("  ❌ 所有 provider 中均无模型配置", Colors.RED)
        sys.exit(1)

    for p in providers:
        color_print(f"   ✅ [{p['name']}] {len(p['models'])} 个模型", Colors.GREEN)
    color_print(f"   ✅ 总计: {total_models} 个模型", Colors.BLUE)

    color_print("\n⚙️  测试配置:", Colors.BLUE)
    color_print("   • 超时: 180秒", Colors.CYAN)
    color_print("   • 模型间隔: 10秒", Colors.CYAN)
    color_print("   • 题目: 简单自我介绍", Colors.CYAN)
    if thinking_mode == "enabled":
        color_print("   • Thinking: 已启用 (think)", Colors.CYAN)
    elif thinking_mode == "disabled":
        color_print("   • Thinking: 已禁用 (nothink)", Colors.CYAN)
    else:
        color_print("   • Thinking: 默认模式（未指定参数）", Colors.CYAN)

    results = []
    total_start = time.time()

    for provider in providers:
        color_print("\n" + "=" * 70, Colors.CYAN)
        color_print(f"  🌐 测试 [{provider['name']}]", Colors.CYAN, bold=True)
        color_print("=" * 70, Colors.CYAN)

        for i, model in enumerate(provider["models"], 1):
            display_name = model["name"]
            api_model_key = model["key"]

            color_print(
                f"\n[{i}/{len(provider['models'])}] {display_name}",
                Colors.BLUE,
                bold=True,
            )
            color_print("-" * 70, Colors.CYAN)

            provider_config = {
                "api_key": provider["api_key"],
                "base_url": provider["base_url"],
            }

            result = test_model(api_model_key, provider_config, thinking_mode)
            result["provider"] = provider["name"]
            result["model"] = display_name
            results.append(result)

            if result["success"]:
                thinking_status = ""
                if result.get("has_reasoning"):
                    thinking_status = Colors.GREEN + "🧠 有Thinking" + Colors.RESET
                else:
                    thinking_status = Colors.YELLOW + "无Thinking" + Colors.RESET
                color_print(
                    f"   ✅ 成功 | ⏱️  {format_response_time(result['response_time'])} | 📝 {format_tokens(result['tokens'])} | {thinking_status}",
                    Colors.GREEN,
                )
                if result.get("content"):
                    content = result["content"]
                    color_print(
                        f"   📝 输出: {content[:100]}{'...' if len(content) > 100 else ''}",
                        Colors.CYAN,
                    )
            else:
                color_print(f"   ❌ 失败 | ⚠️ {result['error']}", Colors.RED)

            if i < len(provider["models"]):
                color_print("   ⏸️  等待 10 秒...", Colors.YELLOW)
                time.sleep(10)

    total_time = time.time() - total_start

    successful = [r for r in results if r["success"]]
    failed = [r for r in results if not r["success"]]

    color_print("\n" + "=" * 70, Colors.CYAN, bold=True)
    color_print("  📊 测试总结", Colors.CYAN, bold=True)
    color_print("=" * 70, Colors.CYAN)
    color_print(f"\n⏱️  总耗时: {total_time:.1f}秒", Colors.BLUE, bold=True)
    color_print(f"📈 结果: {len(successful)}/{len(results)} 成功", Colors.CYAN)

    if successful:
        color_print("\n🏆 速度排行:", Colors.BLUE, bold=True)
        sorted_models = sorted(successful, key=lambda x: x.get("response_time", 999999))
        for i, r in enumerate(sorted_models, 1):
            color_print(
                f"   {i}. [{r['provider']}] {r['model']}: {format_response_time(r['response_time'])}",
                Colors.GREEN,
            )

    if failed:
        color_print("\n❌ 失败模型:", Colors.RED, bold=True)
        for item in failed:
            color_print(
                f"   • [{item['provider']}] {item['model']}: {item['error'][:50]}",
                Colors.RED,
            )

    color_print("\n" + "=" * 70, Colors.CYAN, bold=True)
    if len(failed) == 0:
        color_print("  🎉 所有模型测试成功！", Colors.GREEN, bold=True)
    else:
        color_print(f"  ⚠️ {len(failed)} 个测试失败", Colors.YELLOW, bold=True)
    color_print("=" * 70, Colors.CYAN)

    sys.exit(0 if len(failed) == 0 else 1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        color_print("\n\n⚠️ 测试中断", Colors.YELLOW, bold=True)
        sys.exit(130)
    except Exception as e:
        color_print(f"\n\n❌ 程序异常: {e}", Colors.RED, bold=True)
        import traceback

        traceback.print_exc()
        sys.exit(1)
