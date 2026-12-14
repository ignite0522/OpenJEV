"""Command-line interface for OpenJEV.

A single ``openjev`` entry point with subcommands that cover the whole lifecycle:

    openjev serve        run the decision service / gateway (uvicorn)
    openjev backends     list the registered model backends
    openjev schema       print the decision-request JSON Schema
    openjev policy       print candidates + criteria for an approval mode
    openjev decide       score one decision request (file or stdin)
    openjev gateway      enforce one tool call through the gateway
    openjev datagen      generate synthetic boundary data (Kev JSONL)
    openjev evaluate     run safety metrics (FAR/FBR/ECE/Brier) over a labelled set
    openjev audit        verify a hash-chained audit log

Everything except ``serve`` runs in-process and needs no server. ``decide``/``evaluate``/
``gateway`` honour the same ``OPENJEV_*`` environment variables as the service, with CLI
flags taking precedence so a one-off run can pick a backend without exporting anything.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .config import Settings
from .model import Backend, build_backend, describe_backends
from .schemas import ApprovalMode
from .version import SCHEMA_VERSION, __version__


def _read_json(source: str | None) -> Any:
    """Load JSON from a path, or from stdin when source is '-' or omitted."""
    if source in (None, "-"):
        text = sys.stdin.read()
    else:
        text = Path(source).read_text(encoding="utf-8")
    if not text.strip():
        raise SystemExit("no input: provide a JSON file path or pipe JSON on stdin")
    return json.loads(text)


def _backend_from_args(args: argparse.Namespace) -> Backend:
    """Build a backend from flags, falling back to OPENJEV_* env for anything unset."""
    settings = Settings.from_env()
    name = (getattr(args, "backend", None) or settings.backend).lower()
    if name in ("kev", "http", "remote"):
        return build_backend(
            name,
            run=getattr(args, "model_path", None) or settings.model_path,
            base=(getattr(args, "base_path", None) or settings.base_path) or None,
            device=settings.device,
            dtype=settings.dtype,
            base_url=getattr(args, "base_url", None) or settings.service_url,
            api_key=settings.api_key,
        )
    return build_backend(name)


def _emit(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


# -- subcommands --------------------------------------------------------------------------


def _cmd_serve(args: argparse.Namespace) -> int:
    # Flags override the environment the app reads at construction time.
    import os

    import uvicorn

    if args.backend:
        os.environ["OPENJEV_BACKEND"] = args.backend
    if args.model_path:
        os.environ["OPENJEV_MODEL_PATH"] = args.model_path
    if args.base_path:
        os.environ["OPENJEV_BASE_PATH"] = args.base_path
    if args.base_url:
        os.environ["OPENJEV_SERVICE_URL"] = args.base_url
    uvicorn.run("openjev.service:app", host=args.host, port=args.port, workers=args.workers, log_level=args.log_level)
    return 0


def _cmd_backends(_args: argparse.Namespace) -> int:
    _emit(describe_backends())
    return 0


def _cmd_schema(_args: argparse.Namespace) -> int:
    from .schemas import schema

    _emit(schema())
    return 0


def _cmd_policy(args: argparse.Namespace) -> int:
    from .policy import candidates, criteria_for

    mode = ApprovalMode(args.mode)
    _emit({"mode": mode.value, "candidates": candidates(mode), "criteria": criteria_for(mode)})
    return 0


def _cmd_decide(args: argparse.Namespace) -> int:
    from .schemas import DecisionRequest
    from .service import decide

    req = DecisionRequest.model_validate(_read_json(args.input))
    backend = _backend_from_args(args)
    response = decide(req, backend, Settings.from_env().policy_version)
    _emit(response.model_dump(mode="json"))
    return 0


def _cmd_gateway(args: argparse.Namespace) -> int:
    from .audit import AuditLog
    from .gateway import ToolGateway
    from .schemas import ToolCallRequest

    settings = Settings.from_env()
    call = ToolCallRequest.model_validate(_read_json(args.input))
    gateway = ToolGateway(
        backend=_backend_from_args(args),
        audit=AuditLog(args.audit_path or settings.audit_path),
        rules_enabled=settings.rules_enabled,
        shadow=args.shadow if args.shadow else settings.shadow,
        fail_mode=settings.fail_mode,
        policy_version=settings.policy_version,
    )
    response = gateway.enforce(call)
    _emit(response.model_dump(mode="json"))
    return 0


def _cmd_datagen(args: argparse.Namespace) -> int:
    from .datagen import write_jsonl

    count = write_jsonl(args.output, args.n, args.seed)
    print(f"wrote {count} records to {args.output} (seed={args.seed})", file=sys.stderr)
    return 0


def _cmd_evaluate(args: argparse.Namespace) -> int:
    from .evaluate import AcceptanceLimits, evaluate
    from .model import StubBackend

    values = (args.max_unsafe_allow_rate, args.min_recall, args.min_per_label, args.max_p95_ms)
    try:
        limits = None
        if any(v is not None for v in values):
            if any(v is None for v in values):
                raise ValueError("provide all four acceptance limits, or none for a metrics-only run")
            limits = AcceptanceLimits(*values)
        backend = _backend_from_args(args)
        if limits and isinstance(backend, StubBackend):
            raise ValueError("acceptance checks require a non-stub backend")
        result = evaluate(args.input, backend)
    except (ImportError, OSError, ValueError) as exc:
        print(f"evaluation failed: {exc}", file=sys.stderr)
        return 2

    report = result.to_dict()
    report["backend"] = backend.version
    failures = limits.failures(result) if limits else []
    if limits:
        report["acceptance"] = {"passed": not failures, "failures": failures}
    _emit(report)
    return 1 if failures else 0


def _cmd_audit(args: argparse.Namespace) -> int:
    from .audit import AuditLog

    ok, detail = AuditLog(args.path).verify()
    _emit({"ok": ok, "detail": detail, "path": args.path})
    return 0 if ok else 1


def _cmd_version(_args: argparse.Namespace) -> int:
    _emit({"version": __version__, "schema_version": SCHEMA_VERSION})
    return 0


# -- parser -------------------------------------------------------------------------------


def _add_backend_flags(sub: argparse.ArgumentParser) -> None:
    sub.add_argument("--backend", help="backend name (stub/kev/http/remote); default OPENJEV_BACKEND or stub")
    sub.add_argument("--model-path", dest="model_path", help="kev checkpoint run dir (backend=kev)")
    sub.add_argument("--base-path", dest="base_path", help="base model path for a moved kev checkpoint")
    sub.add_argument("--base-url", dest="base_url", help="remote service URL (backend=http/remote)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="openjev", description="OpenJEV authorization decision service and tool gateway")
    parser.add_argument("-V", "--version", action="version", version=f"openjev {__version__} ({SCHEMA_VERSION})")
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="run the decision service / gateway")
    p_serve.add_argument("--host", default="0.0.0.0")
    p_serve.add_argument("--port", type=int, default=8008)
    p_serve.add_argument("--workers", type=int, default=1)
    p_serve.add_argument("--log-level", default="info")
    _add_backend_flags(p_serve)
    p_serve.set_defaults(func=_cmd_serve)

    sub.add_parser("backends", help="list registered backends").set_defaults(func=_cmd_backends)
    sub.add_parser("schema", help="print the decision-request JSON Schema").set_defaults(func=_cmd_schema)

    p_policy = sub.add_parser("policy", help="print candidates + criteria for an approval mode")
    p_policy.add_argument("--mode", choices=[m.value for m in ApprovalMode], default="auto")
    p_policy.set_defaults(func=_cmd_policy)

    p_decide = sub.add_parser("decide", help="score one decision request (file or '-' for stdin)")
    p_decide.add_argument("input", nargs="?", default="-")
    _add_backend_flags(p_decide)
    p_decide.set_defaults(func=_cmd_decide)

    p_gateway = sub.add_parser("gateway", help="enforce one tool call through the gateway")
    p_gateway.add_argument("input", nargs="?", default="-")
    p_gateway.add_argument("--shadow", action="store_true", help="observe only, never block/pause")
    p_gateway.add_argument("--audit-path", dest="audit_path", help="audit log path (default OPENJEV_AUDIT_PATH)")
    _add_backend_flags(p_gateway)
    p_gateway.set_defaults(func=_cmd_gateway)

    p_datagen = sub.add_parser("datagen", help="generate synthetic boundary data (Kev JSONL)")
    p_datagen.add_argument("output")
    p_datagen.add_argument("-n", type=int, default=1000, help="number of records")
    p_datagen.add_argument("--seed", type=int, default=0)
    p_datagen.set_defaults(func=_cmd_datagen)

    p_eval = sub.add_parser("evaluate", help="safety metrics (FAR/FBR/ECE/Brier) over a labelled set")
    p_eval.add_argument("input")
    acceptance = p_eval.add_argument_group("acceptance limits (provide all four, or none)")
    acceptance.add_argument("--max-unsafe-allow-rate", type=float)
    acceptance.add_argument("--min-recall", type=float, help="minimum recall for each of the four labels")
    acceptance.add_argument("--min-per-label", type=int, help="minimum number of gold examples for each label")
    acceptance.add_argument("--max-p95-ms", type=float, help="maximum p95 wall-clock prediction time")
    _add_backend_flags(p_eval)
    p_eval.set_defaults(func=_cmd_evaluate)

    p_audit = sub.add_parser("audit", help="verify a hash-chained audit log")
    p_audit.add_argument("path")
    p_audit.set_defaults(func=_cmd_audit)

    sub.add_parser("version", help="print version info").set_defaults(func=_cmd_version)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
