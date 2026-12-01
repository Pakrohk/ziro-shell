"""Tests for SPEC-025 M01-M05 Defer Decomposition."""
import subprocess
from pathlib import Path
import pytest

@pytest.mark.unit
def test_queue_shim_size_under_25_lines():
    from core.build import render_defer_core
    shim = render_defer_core(Path("/fake/defer"), [])
    lines = [l for l in shim.splitlines() if l.strip()]
    assert len(lines) < 25, f"Shim has {len(lines)} lines, must be < 25"

@pytest.mark.integration
def test_defer_queue_flushes_correctly():
    cmd = (
        'source ~/.config/ziro/boot.zsh 2>/dev/null; '
        'ziro-defer "echo FLUSH_TEST_PASSED > /tmp/ziro_defer_decomp_test.txt"; '
        '_ziro_defer_flush; '
        '_ziro_defer_core_dispatch_stage 5; '
        'cat /tmp/ziro_defer_decomp_test.txt'
    )
    res = subprocess.run(["zsh", "-f", "-c", cmd], capture_output=True, text=True, timeout=5)
    assert res.returncode == 0
    assert "FLUSH_TEST_PASSED" in res.stdout

@pytest.mark.integration
def test_lazy_modules_loaded_on_demand():
    cmd = (
        'source ~/.config/ziro/boot.zsh 2>/dev/null; '
        'ziro-defer --after=foo "echo hi"; '
        '_ziro_defer_flush; '
        'echo "DAG_LOADED=${_ZIRO_DEFER_LOADED_MODULES[dag]:-0}"'
    )
    res = subprocess.run(["zsh", "-f", "-c", cmd], capture_output=True, text=True, timeout=5)
    assert res.returncode == 0
    assert "DAG_LOADED=1" in res.stdout


# ─── Regression: `_ziro_defer_run` not found + FUNCNEST recursion in the queue shim ───
import shutil

_DEFER_DIR = Path(__file__).resolve().parent.parent / "ziro-defer"
_needs_zsh = pytest.mark.skipif(shutil.which("zsh") is None, reason="zsh not installed")


def _run_shim(tmp_path, defer_root, body):
    """Hermetic: render the shim to a temp file and drive it in a bare `zsh -f`."""
    from core.build import render_defer_core
    shim = tmp_path / "shim.zsh"
    shim.write_text(render_defer_core(defer_root, []) + "\n", encoding="utf-8")
    script = f"FUNCNEST=50; source {shim}; autoload -Uz add-zsh-hook; {body}"
    return subprocess.run(["zsh", "-f", "-c", script], capture_output=True, text=True, timeout=10)


@_needs_zsh
@pytest.mark.integration
def test_shim_never_references_undefined_run_function():
    from core.build import render_defer_core
    shim = render_defer_core(Path("/fake/defer"), [])
    assert "_ziro_defer_run" not in shim
    # shim precmd hook must not share the real hook's name (self-recursion -> FUNCNEST)
    assert "add-zsh-hook precmd _ziro_defer_core_dispatch_precmd" not in shim


@_needs_zsh
@pytest.mark.integration
def test_shim_missing_runtime_does_not_recurse_or_spam(tmp_path):
    body = (
        'ziro-defer --stage=5 "echo a"; ziro-defer --stage=5 "echo b"; '
        '_ziro_defer_core_hooks_install; '
        '_ziro_defer_shim_precmd; _ziro_defer_shim_precmd; _ziro_defer_shim_precmd; echo SURVIVED'
    )
    res = _run_shim(tmp_path, tmp_path / "does-not-exist", body)
    assert "SURVIVED" in res.stdout
    assert "maximum nested function level" not in res.stderr
    assert "command not found" not in res.stderr
    assert res.stderr.count("defer runtime not found") == 1  # reported once, not per task


@_needs_zsh
@pytest.mark.integration
def test_shim_replays_queue_through_real_runtime(tmp_path):
    out = tmp_path / "out.txt"
    body = (
        f'ziro-defer --stage=5 "echo first > {out}"; '           # redirect must be deferred, not applied at queue time
        f'[[ -e {out} ]] && echo RAN_EARLY; '
        '_ziro_defer_core_hooks_install; _ziro_defer_shim_precmd; _ziro_defer_shim_precmd; '
        f'cat {out}; echo "LOADED=$_ZIRO_DEFER_LOADED QUEUE=${{#_ZIRO_DEFER_QUEUE}}"'
    )
    res = _run_shim(tmp_path, _DEFER_DIR, body)
    assert "RAN_EARLY" not in res.stdout
    assert "first" in res.stdout
    assert "LOADED=1 QUEUE=0" in res.stdout
    assert "command not found" not in res.stderr
