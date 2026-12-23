"""Local owner CLI for live-service backup, validation and restore activation."""
import argparse
import json
from pathlib import Path
import sys
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description="通过当前Windows用户的受限文件通道请求运行中的服务维护；不提供浏览器维护接口。")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--request-id", help="重试时使用首次操作的32位十六进制标识")
    parser.add_argument("--run-id", help="重试时同时提供首次服务运行标识，拒绝在新服务中自动重做")
    parser.add_argument("--timeout", type=float, default=120)
    operations = parser.add_subparsers(dest="action", required=True)
    operations.add_parser("backup")
    operations.add_parser("shutdown", help="请求本次服务正常退出；等待已受理工作完成，不强杀进程；回执不代表已退出")
    operations.add_parser("asset-audit", help="只读核对cases/assets登记、缺失和摘要异常；未登记不等于可删除，不执行清理")
    operations.add_parser("ai-status", help="读取下次启动的主机AI配置版本，不显示密钥或环境变量值")
    probe = operations.add_parser("ai-test", help="显式向当前运行配置发送固定测试文字，不含病例；可能产生AI服务费用")
    probe.add_argument("--expected-revision", type=int, required=True, help="当前服务已加载的主机AI版本；保存新配置后先重启")
    probe.add_argument("--target", choices=("main", "task"), default="main", help="测试主模型或标题/追问辅助模型")
    ai = operations.add_parser("ai-configure", help="配置主机AI连接，成功后要求重启，不发送测试请求")
    ai.add_argument("--expected-revision", type=int, required=True)
    ai.add_argument("--enabled", choices=("yes", "no"), required=True)
    ai.add_argument("--base-url", required=True, help="http(s)接口地址，不含凭据、查询参数或片段")
    ai.add_argument("--model", required=True)
    ai.add_argument("--task-model", default="", help="标题/追问模型；空值沿用主AI模型")
    credentials = ai.add_mutually_exclusive_group()
    credentials.add_argument("--key-env", help="环境变量名称，不是Key值；省略所有凭据选项则保留当前来源")
    credentials.add_argument("--prompt-key", action="store_true", help="不保存Key，每次交互式启动服务时隐藏输入")
    credentials.add_argument("--save-key", action="store_true", help="现在隐藏输入Key，以Windows当前用户加密保存；不接受命令行Key值")
    relocate = operations.add_parser("relocate", help="复制当前工作区到新目录并切换下次启动，保留旧目录；模型和秘密不复制")
    relocate.add_argument("--target", required=True, help="当前工作区之外、尚不存在的新目录")
    operations.add_parser("result", help="仅凭原标识读取保留回执，不执行或重做操作")
    operations.add_parser("selection", help="只读原启动锚点当前选中的工作区，便于恢复后重启及失联核对")
    operations.add_parser("model-status", help="以原启动锚点读取下一次启动的主机模型登记和配置版本")
    inspect = operations.add_parser("inspect")
    inspect.add_argument("--archive", required=True)
    restore = operations.add_parser("restore", help="校验后恢复到新目录并切换下次启动配置，旧服务只读直到重启")
    restore.add_argument("--archive", required=True)
    restore.add_argument("--target", required=True, help="当前工作区之外、尚不存在的新目录")
    restore.add_argument("--expected-sha256", required=True, help="inspect返回的备份摘要；变化时拒绝执行")
    model = operations.add_parser("model-check", help="对可信来源的本地权重做离线CPU兼容预检；通过本身不启用模型")
    model.add_argument("--path", required=True)
    model.add_argument("--expected-sha256", required=True, help="待检查文件的SHA-256，可由Get-FileHash取得")
    register = operations.add_parser("model-register", help="登记已预检内容并选择下次启动配置；旧服务禁写至重启")
    register.add_argument("--check-run-id", required=True)
    register.add_argument("--check-request-id", required=True)
    register.add_argument("--expected-revision", type=int, required=True)
    register.add_argument("--name", required=True)
    register.add_argument("--make-default", action="store_true", help="设为缺省配置的新工作区默认模型，不替换已保存检测偏好")
    args = parser.parse_args()
    from src.dental_detection.host_control_client import submit, endpoint, result
    if bool(args.request_id) != bool(args.run_id):
        parser.error("重试须同时提供--request-id和--run-id。")
    if args.action == "result" and not args.request_id:
        parser.error("result须提供原--request-id和--run-id。")
    selected = dict(action=args.action)
    if args.action == "ai-test":
        selected.update(expected_revision=args.expected_revision, target=args.target)
    if args.action == "ai-configure":
        selected.update(expected_revision=args.expected_revision, connection=dict(enabled=args.enabled == "yes",
            base_url=args.base_url.strip(), model=args.model.strip(), task_model=args.task_model.strip(),
            credential_source="environment" if args.key_env is not None else "prompt" if args.prompt_key else "protected" if args.save_key else "preserve", key_env=args.key_env or ""))
    if args.action == "relocate":
        selected["target"] = str(Path(args.target).expanduser().resolve())
    if args.action in {"inspect", "restore"}:
        selected["archive"] = str(Path(args.archive).expanduser().resolve())
    if args.action == "restore":
        selected.update(target=str(Path(args.target).expanduser().resolve()), expected_sha256=args.expected_sha256)
    if args.action == "model-check":
        selected.update(path=str(Path(args.path).expanduser().resolve()), expected_sha256=args.expected_sha256.lower())
    if args.action == "model-register":
        selected.update(check_run_id=args.check_run_id, check_request_id=args.check_request_id,
            expected_revision=args.expected_revision, name=args.name, make_default=args.make_default)
    try:
        if args.action == "ai-configure" and args.save_key:
            from src.dental_detection.host_credentials import prompt_key, protect_key
            if args.request_id:
                from src.dental_detection.host_control_files import command, control_folder, control_path, read_json
                previous = read_json(control_path(control_folder(args.workspace, args.run_id), args.request_id + ".request.json"))
                if not isinstance(previous, dict) or previous.get("run_id") != args.run_id or previous.get("request_id") != args.request_id:
                    raise ValueError("Original AI request identity unavailable")
                original = command(previous.get("command"))
                if original.get("action") != "ai-configure":
                    raise ValueError("Original request is not AI configuration")
                comparable = {**original, "connection": {name: value for name, value in original["connection"].items() if name != "protected_key"}}
                if comparable != selected:
                    raise ValueError("Retry arguments do not match the original AI configuration")
                selected = original
            else:
                selected["connection"]["protected_key"] = protect_key(prompt_key())
        if args.action == "ai-status":
            from src.dental_detection.host_ai import HostAiConnection
            print(json.dumps(HostAiConnection(args.workspace).status(), ensure_ascii=False, indent=2))
            return 0
        if args.action == "model-status":
            from src.dental_detection.host_models import HostModels
            print(json.dumps(HostModels(args.workspace).status(), ensure_ascii=False, indent=2))
            return 0
        if args.action == "selection":
            from src.dental_detection.launch_workspace import LaunchWorkspace
            selection = LaunchWorkspace(args.workspace)
            state = selection.read()
            print(json.dumps(dict(origin=str(selection.origin), active=state["active"] if state else str(selection.origin),
                revision=state["revision"] if state else 0, restore_id=state["restore_id"] if state else None), ensure_ascii=False, indent=2))
            return 0
        if args.action == "result":
            response = result(args.workspace, args.run_id, args.request_id)
            print(json.dumps(response, ensure_ascii=False, indent=2))
            return 0 if response["status"] == "succeeded" else 1
        run_id = args.run_id or endpoint(args.workspace)["run_id"]
        request_id = args.request_id or uuid4().hex
        print(f"request_id={request_id}; run_id={run_id}; preserve both IDs for an explicit retry", file=sys.stderr, flush=True)
        response = submit(args.workspace, selected, request_id=request_id, expected_run_id=run_id, timeout=args.timeout)
    except (OSError, ValueError, TimeoutError) as exc:
        # Local diagnostic only; no exception is forwarded to browser clients.
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(response, ensure_ascii=False, indent=2))
    succeeded = response["status"] == "succeeded"
    if args.action == "ai-test" and succeeded:
        succeeded = response["result"]["connected"]
    return 0 if succeeded else 1


if __name__ == "__main__":
    raise SystemExit(main())
