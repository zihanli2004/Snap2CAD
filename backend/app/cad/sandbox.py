"""AST security auditor and isolated subprocess runner for CadQuery execution."""

from __future__ import annotations

import ast
import json
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.cad.exporter import extract_params, stl_to_glb


ALLOWED_IMPORT_ROOTS = frozenset({"cadquery", "math", "numpy"})

FORBIDDEN_CALL_NAMES = frozenset({
    "open",
    "eval",
    "exec",
    "compile",
    "__import__",
    "getattr",
    "setattr",
    "delattr",
    "globals",
    "locals",
    "vars",
    "input",
    "breakpoint",
    "memoryview",
    "exit",
    "quit",
    "help",
    "dir",
})

FORBIDDEN_IMPORT_ROOTS = frozenset({
    "os",
    "sys",
    "subprocess",
    "pathlib",
    "socket",
    "shutil",
    "ctypes",
    "importlib",
    "builtins",
    "io",
    "pickle",
    "tempfile",
    "glob",
    "urllib",
    "http",
    "requests",
    "httpx",
    "multiprocessing",
    "threading",
    "signal",
    "inspect",
    "gc",
    "pty",
    "fcntl",
})


@dataclass
class ASTAuditResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class SandboxExecutionResult:
    ok: bool
    timed_out: bool = False
    ast_errors: list[str] = field(default_factory=list)
    error_type: str = ""
    error_message: str = ""
    traceback_short: str = ""
    duration_s: float = 0.0
    diagnostics: dict[str, Any] = field(default_factory=dict)
    params: dict[str, float | int] = field(default_factory=dict)
    script_path: Path | None = None
    step_path: Path | None = None
    stl_path: Path | None = None
    glb_path: Path | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "timed_out": self.timed_out,
            "ast_errors": self.ast_errors,
            "error_type": self.error_type,
            "error_message": self.error_message,
            "traceback_short": self.traceback_short,
            "duration_s": round(self.duration_s, 3),
            "diagnostics": self.diagnostics,
            "params": self.params,
        }


def diagnose_cad_error_hint(error_type: str, error_message: str, traceback_short: str = "") -> str:
    """Return a targeted CadQuery 2.8 API fix hint for high-frequency LLM mistakes."""
    blob = f"{error_type}: {error_message}\n{traceback_short}"
    low = blob.lower()
    hints: list[str] = []

    if "loft()" in low and ("multiple values" in low or "ruled" in low or "takes" in low):
        hints.append(
            "【CadQuery 2.8 API 纠正】Workplane.loft() 严禁传入截面列表！必须在一个 Workplane 链上通过 "
            "`.workplane(offset=dy)` 依次绘制各闭合截面（如 `.polyline(pts).close()`），最后调用 `.loft(ruled=False)`。"
        )
    if "mirror()" in low and ("unexpected keyword" in low or "base" in low or "normal" in low):
        hints.append(
            "【CadQuery 2.8 API 纠正】Workplane.mirror() 没有 `base`/`normal` 参数！镜像请直接写 `obj.mirror('YZ')` 或 `obj.mirror('XZ')`。"
        )
    if "fillet()" in low and ("positional arguments" in low or "takes" in low):
        hints.append(
            "【CadQuery 2.8 API 纠正】Workplane.fillet(r) 只接受 1 个半径参数！必须先选边再调用：`body.edges('>Z').fillet(r)`，不要写 `body.fillet(r, edges)`。"
        )
    if "workplane.__init__()" in low and "offset" in low:
        hints.append(
            "【CadQuery 2.8 API 纠正】`cq.Workplane('XY', offset=...)` 非法！正确写法为 `cq.Workplane('XY').workplane(offset=z)`。"
        )
    if "has no attribute 'sweep'" in low or ("sweep" in low and ("wire" in low or "typeerror" in low or "brep_api" in low)):
        hints.append(
            "【CadQuery 2.8 API 纠正】sweep 必须在截面 Workplane 上调用并传入路径：`prof.sweep(path)`（不是 `path.sweep(prof)`！）。"
            "最稳健写法：`w = path.val(); prof = cq.Workplane(cq.Plane(origin=w.positionAt(0.0), normal=w.tangentAt(0.0))).circle(r); solid = prof.sweep(path)`。"
        )
    if "gc_makearcofcircle" in low:
        hints.append(
            "【CadQuery 2.8 API 纠正】threePointArc 报错说明三点重合或共线（或半径非法），请确保起点、中点、终点互不相同且不共线，或改用 `.spline(pts)`。"
        )
    if "has no attribute 'copy'" in low or "has no attribute 'arcto'" in low or "has no attribute 'radius'" in low:
        hints.append(
            "【CadQuery 2.8 API 纠正】Workplane 不存在 `copy()` / `arcTo()` / `radius()` 方法；请每次直接新建 `cq.Workplane('XZ')`，画弧用 `.threePointArc(mid, end)` 或 `.radiusArc(end, r)`。"
        )
    if "makecircle" in low and "unexpected keyword" in low:
        hints.append(
            "【CadQuery 2.8 API 纠正】不要直接调用底层 `Wire.makeCircle(pnt=...)`，请使用 `cq.Workplane(...).circle(r)`。"
        )
    if "has no attribute 'slot2d'" in low:
        hints.append(
            "【CadQuery 2.8 API 纠正】CadQuery 槽口方法名为 `.slot2D(length, diameter)`（注意大写 D），不是 `slot2d`。"
        )
    if "no pending wires" in low:
        hints.append(
            "【CadQuery 2.8 API 纠正】`No pending wires present` 说明当前 Workplane 栈上缺少闭合草图线框，请在 `.extrude()`/`.revolve()`/`.loft()` 前确认调用了 `.polyline(...).close()` 或 `.circle(r)`。"
        )
    if "has no attribute 'getangle'" in low or ("selector" in low and "tuple" in low):
        hints.append(
            "【CadQuery 2.8 API 纠正】选择器如 `DirectionNthSelector`/`ParallelDirSelector` 必须传入 `cq.Vector(x, y, z)`（不能传裸 tuple），更推荐直接用字符串选择器如 `.edges('<Z')` / `.edges('>Z')`。"
        )
    if "cannot find a solid on the stack" in low:
        hints.append(
            "【CadQuery 2.8 API 纠正】`Cannot find a solid on the stack` 说明在没有母实体的新 Workplane 上调用了 `.cutThruAll()`/`.cutBlind()`！"
            "最稳健改法：单独拉伸切刀实体 `cutter = cq.Workplane(...).extrude(...)`，然后显式执行 `body = body.cut(cutter)`。"
        )
    if "unexpected keyword argument 'mode'" in low:
        hints.append(
            "【CadQuery 2.8 API 纠正】CadQuery 的 `.circle()`/`.rect()` 不支持 `mode='s'` 参数！请先单独拉伸切刀实体再调用 `body = body.cut(cutter)`。"
        )
    if "bsplclib::interpolate" in low or "standard_outofrange" in low:
        hints.append(
            "【CadQuery 2.8 API 纠正】`BSplCLib::Interpolate` 报错说明 `.spline(pts)` 中存在重复/距离过近的相邻控制点（注意：`periodic=True` 时不要把起点重复写在末尾！）。"
            "请过滤间距 < 0.5mm 的重复点，或改用 `.polyline(pts).close()` / `.threePointArc(...)`。"
        )
    return "\n".join(hints)


def _detect_swallowed_feature_try_blocks(tree: ast.AST) -> list[str]:
    """Detect broad try/except blocks that silently swallow failures of core geometry ops (not fillet/chamfer)."""
    warnings: list[str] = []
    allowed_try_attrs = {"fillet", "chamfer", "edges", "faces", "vals", "size", "all"}
    core_geom_attrs = {"union", "cut", "sweep", "loft", "revolve", "extrude", "mirror", "shell", "sphere", "box", "cylinder"}

    for node in ast.walk(tree):
        if not isinstance(node, ast.Try):
            continue
        # Only inspect try blocks that have a handler which swallows exceptions (no bare Raise)
        swallows = any(
            not any(isinstance(sub, ast.Raise) for sub in ast.walk(handler))
            for handler in node.handlers
        )
        if not swallows:
            continue

        body_attrs: set[str] = set()
        body_calls: set[str] = set()
        for sub in ast.walk(ast.Module(body=node.body, type_ignores=[])):
            if isinstance(sub, ast.Attribute):
                body_attrs.add(sub.attr)
            elif isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
                body_calls.add(sub.func.id)

        has_fillet_only = bool(body_attrs & {"fillet", "chamfer"}) and not bool(body_attrs & core_geom_attrs)
        if has_fillet_only:
            continue

        suspicious_ops = sorted(body_attrs & core_geom_attrs)
        assigns_result_in_except = any(
            isinstance(sub, ast.Name) and sub.id == "result" and isinstance(sub.ctx, ast.Store)
            for handler in node.handlers
            for sub in ast.walk(handler)
        )
        if suspicious_ops or assigns_result_in_except:
            ops_str = ", ".join(suspicious_ops) if suspicious_ops else ", ".join(sorted(body_calls)) or "核心建模代码"
            warnings.append(
                f"第 {node.lineno} 行检测到 try/except 包裹核心建模操作（{ops_str}）并静默吞掉异常；"
                "请移除主体结构的 try/except（只允许对末端 fillet/chamfer 使用 try/except），确保部件报错能暴露并被修复"
            )
    return warnings


def audit_code_ast(code: str) -> ASTAuditResult:
    """Strictly inspect generated Python code AST against import and builtin whitelists."""
    errors: list[str] = []
    warnings: list[str] = []

    if not code or not code.strip():
        return ASTAuditResult(ok=False, errors=["代码为空"])

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return ASTAuditResult(ok=False, errors=[f"Python 语法错误 (第 {exc.lineno} 行): {exc.msg}"])

    has_result_assign = False
    has_params_assign = False

    for node in ast.walk(tree):
        # 1. Import whitelist
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in FORBIDDEN_IMPORT_ROOTS or root not in ALLOWED_IMPORT_ROOTS:
                    errors.append(f"禁止导入模块: '{alias.name}' (仅允许 cadquery, math, numpy)")
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                errors.append("禁止使用相对导入")
            elif node.module:
                root = node.module.split(".")[0]
                if root in FORBIDDEN_IMPORT_ROOTS or root not in ALLOWED_IMPORT_ROOTS:
                    errors.append(f"禁止从模块导入: '{node.module}' (仅允许 cadquery, math, numpy)")

        # 2. Forbidden direct calls & 3-arg type() dynamic class creation
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                if node.func.id in FORBIDDEN_CALL_NAMES:
                    errors.append(f"禁止调用危险内置函数: '{node.func.id}()'")
                elif node.func.id == "type" and len(node.args) >= 3:
                    errors.append("禁止使用三参数 type() 动态构造类")
            elif isinstance(node.func, ast.Attribute):
                if node.func.attr in {"system", "popen", "execv", "spawn", "remove", "unlink", "rmdir"}:
                    errors.append(f"禁止调用危险方法: '.{node.func.attr}()'")

        # 3. Block dunder attribute escapes (__class__, __subclasses__, __builtins__, etc.)
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__") and node.attr.endswith("__"):
                errors.append(f"禁止访问双下划线魔术属性: '.{node.attr}'")

        # 4. Block direct reference to __builtins__ / __import__ / __loader__
        elif isinstance(node, ast.Name):
            if node.id in {"__builtins__", "__import__", "__loader__", "__spec__", "__file__"}:
                errors.append(f"禁止访问受限标识符: '{node.id}'")

        # 5. Track required outputs
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    if target.id == "result":
                        has_result_assign = True
                    elif target.id == "PARAMS":
                        has_params_assign = True
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.target.id == "result":
                has_result_assign = True
            elif node.target.id == "PARAMS":
                has_params_assign = True

    if not has_result_assign:
        errors.append("代码必须将最终 CadQuery 建模结果赋值给全局变量 `result`")
    if not has_params_assign:
        warnings.append("代码未显式声明顶层 `PARAMS = {...}` 字典，参数表单直改功能将不可用")
    warnings.extend(_detect_swallowed_feature_try_blocks(tree))

    return ASTAuditResult(ok=len(errors) == 0, errors=errors, warnings=warnings)


def _kill_process_tree(proc: subprocess.Popen[str]) -> None:
    """Terminate subprocess and its entire process group cleanly across platforms."""
    try:
        if os.name == "posix":
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        else:
            proc.kill()
    except ProcessLookupError:
        pass
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def run_cad_code(
    code: str,
    output_dir: Path,
    *,
    timeout_seconds: int = 15,
    export_glb: bool = True,
) -> SandboxExecutionResult:
    """
    Execute CadQuery modeling code inside an AST-audited, timeout-guarded isolated subprocess.
    Produces `model.py`, `model.step`, `model.stl`, `diagnostics.json`, and optional `model.glb`.
    """
    t0 = time.perf_counter()
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    script_path = output_dir / "model.py"
    script_path.write_text(code, encoding="utf-8")

    # 1. AST Security Audit
    audit = audit_code_ast(code)
    if not audit.ok:
        return SandboxExecutionResult(
            ok=False,
            ast_errors=audit.errors,
            error_type="SecurityAuditError",
            error_message="; ".join(audit.errors),
            traceback_short="\n".join(audit.errors),
            duration_s=time.perf_counter() - t0,
            script_path=script_path,
        )

    params: dict[str, float | int] = {}
    try:
        params = extract_params(code)
    except Exception:
        params = {}

    diag_path = output_dir / "diagnostics.json"
    if diag_path.exists():
        diag_path.unlink()

    # Ensure subprocess can import `app.cad.runner_worker`
    backend_root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    existing_pypath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{backend_root}{os.pathsep}{existing_pypath}" if existing_pypath else str(backend_root)
    env["PYTHONUTF8"] = "1"
    env.setdefault("OMP_NUM_THREADS", "2")
    env.setdefault("OPENBLAS_NUM_THREADS", "2")

    # Wall-clock timeout is strictly enforced by proc.communicate(timeout=timeout_seconds);
    # set RLIMIT_CPU generously so multi-threaded OCCT/TBB ops aren't falsely killed by SIGXCPU in ~1s wall time.
    cpu_limit = max(timeout_seconds * 8, 120)
    cmd = [
        sys.executable,
        "-m",
        "app.cad.runner_worker",
        "--script",
        str(script_path),
        "--out-dir",
        str(output_dir),
        "--cpu-limit",
        str(cpu_limit),
    ]

    popen_kwargs: dict[str, Any] = {
        "cwd": str(backend_root),
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "env": env,
    }
    if os.name == "posix":
        popen_kwargs["start_new_session"] = True

    proc = subprocess.Popen(cmd, **popen_kwargs)
    try:
        stdout, stderr = proc.communicate(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        try:
            proc.communicate(timeout=3)
        except Exception:
            pass
        return SandboxExecutionResult(
            ok=False,
            timed_out=True,
            error_type="TimeoutError",
            error_message=f"CAD 执行超时（超过 {timeout_seconds}s 熔断上限），可能存在死循环或复杂布尔退化",
            traceback_short=f"TimeoutError: Subprocess exceeded {timeout_seconds}s limit and was terminated.",
            duration_s=time.perf_counter() - t0,
            params=params,
            script_path=script_path,
        )

    duration = time.perf_counter() - t0

    # Read worker diagnostics if emitted
    worker_data: dict[str, Any] = {}
    if diag_path.exists():
        try:
            worker_data = json.loads(diag_path.read_text(encoding="utf-8"))
        except Exception:
            worker_data = {}

    if proc.returncode != 0 or not worker_data.get("ok"):
        sigxcpu_code = -int(getattr(signal, "SIGXCPU", 24))
        if proc.returncode == sigxcpu_code:
            err_type = "TimeoutError"
            err_msg = "CAD 子进程 CPU 耗时超限被熔断（常见原因：对复杂曲面使用了全局或 '#Z' 批量倒角、或复杂自交扫掠/布尔运算）"
        else:
            err_type = worker_data.get("error_type") or (
                "SegfaultOrCrash" if proc.returncode < 0 else "CADRuntimeError"
            )
            err_msg = (
                worker_data.get("error_message")
                or (stderr.strip().splitlines()[-1] if stderr and stderr.strip() else f"子进程异常退出 (exit={proc.returncode})")
            )
        tb_short = worker_data.get("traceback_short") or stderr.strip()[-1500:] or stdout.strip()[-1500:]
        return SandboxExecutionResult(
            ok=False,
            error_type=err_type,
            error_message=err_msg,
            traceback_short=tb_short,
            duration_s=duration,
            diagnostics=worker_data.get("diagnostics", {}),
            params=params,
            script_path=script_path,
        )

    step_path = output_dir / "model.step"
    stl_path = output_dir / "model.stl"
    glb_path: Path | None = None

    if export_glb and stl_path.exists():
        try:
            glb_path = stl_to_glb(stl_path, output_dir / "model.glb")
        except Exception as exc:
            return SandboxExecutionResult(
                ok=False,
                error_type="GLBExportError",
                error_message=f"STL 转 GLB 失败: {exc}",
                traceback_short=str(exc),
                duration_s=time.perf_counter() - t0,
                diagnostics=worker_data.get("diagnostics", {}),
                params=params,
                script_path=script_path,
                step_path=step_path if step_path.exists() else None,
                stl_path=stl_path,
            )

    diagnostics = worker_data.get("diagnostics", {})
    if audit.warnings:
        existing_warns = list(diagnostics.get("runtime_warnings") or [])
        for w in audit.warnings:
            if "try/except 包裹核心建模操作" in w and w not in existing_warns:
                existing_warns.append(w)
        if existing_warns:
            diagnostics["runtime_warnings"] = existing_warns

    return SandboxExecutionResult(
        ok=True,
        duration_s=time.perf_counter() - t0,
        diagnostics=diagnostics,
        params=params,
        script_path=script_path,
        step_path=step_path if step_path.exists() else None,
        stl_path=stl_path if stl_path.exists() else None,
        glb_path=glb_path,
    )
