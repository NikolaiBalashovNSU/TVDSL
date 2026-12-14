from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import re
import shutil
import subprocess
from .parser import parse_source
from .lexer import LexError
from .semantic import analyze
from .bytecode import BytecodeEmitter
from .codegen import CodegenError, JAVA_KEYWORDS
from .ir import IRGenerator, optimize as optimize_ir, format_ir, cfg_to_dot

RUNTIME_SOURCE = Path(__file__).parent / "runtime" / "ImmutableIntArray.java"
RUNNER_SOURCE = Path(__file__).parent / "runtime" / "FunnyRunner.java"

@dataclass
class CompileResult:
    class_name: str
    class_file: Path
    output_dir: Path
    ir_file: Path
    cfg_files: list[Path]
    emitter: str = "Funny bytecode emitter (class-file version 49)"

class CompileFailure(Exception):
    pass

def _default_class_name(source_name: str) -> str:
    stem = Path(source_name).stem or "FunnyModule"
    cleaned = re.sub(r"[^A-Za-z0-9_$]", "_", stem)
    if not cleaned or not (cleaned[0].isalpha() or cleaned[0] in "_$"):
        cleaned = "Funny_" + cleaned
    if cleaned in JAVA_KEYWORDS:
        cleaned += "Module"
    return cleaned

def _compile_runtime(out: Path) -> None:
    javac = shutil.which("javac")
    if javac is None:
        raise CompileFailure("не найден javac. Установите JDK 8+ и добавьте javac в PATH")
    if not RUNTIME_SOURCE.exists() or not RUNNER_SOURCE.exists():
        raise CompileFailure("не найдены исходники runtime/launcher")
    command = [javac, "-source", "8", "-target", "8", "-g:none", "-d", str(out), str(RUNTIME_SOURCE), str(RUNNER_SOURCE)]
    proc = subprocess.run(command, text=True, capture_output=True)
    if proc.returncode != 0:
        details = (proc.stdout + "\n" + proc.stderr).strip()
        raise CompileFailure("не удалось собрать runtime/launcher:\n" + details)

def compile_source(source: str, *, source_name: str = "Main.funny", output_dir: str | Path = "build", class_name: str | None = None) -> CompileResult:
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    name = class_name or _default_class_name(source_name)
    if not re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", name):
        raise CompileFailure(f"некорректное имя генерируемого класса: {name!r}")
    class_file = out / f"{name}.class"
    if class_file.exists(): class_file.unlink()
    stale_files = [out / f"{name}.tac"] + list(out.glob(f"{name}_*.cfg.dot"))
    for stale in stale_files:
        if stale.exists(): stale.unlink()

    try:
        program = parse_source(source)
    except Exception as exc:
        raise CompileFailure(str(exc)) from exc

    analyzer = analyze(program)
    if analyzer.errors:
        formatted = "\n".join(str(e) for e in analyzer.errors)
        raise CompileFailure(formatted)

    ir_program = IRGenerator().generate(program)
    optimize_ir(ir_program)
    try:
        class_bytes = BytecodeEmitter(name).emit(program, ir_program)
    except (CodegenError, ValueError, OverflowError) as exc:
        raise CompileFailure(f"ошибка генерации JVM-байт-кода: {exc}") from exc

    _compile_runtime(out)
    class_file.write_bytes(class_bytes)

    ir_file = out / f"{name}.tac"
    ir_file.write_text(format_ir(ir_program), encoding="utf-8")
    cfg_files = []
    for fn in ir_program.functions:
        cfg_path = out / f"{name}_{fn.name}.cfg.dot"
        cfg_path.write_text(cfg_to_dot(fn), encoding="utf-8")
        cfg_files.append(cfg_path)

    return CompileResult(name, class_file, out, ir_file, cfg_files)

def compile_file(path: str | Path, *, output_dir: str | Path | None = None, class_name: str | None = None) -> CompileResult:
    source_path = Path(path).resolve()
    if not source_path.exists():
        raise CompileFailure(f"файл не найден: {source_path}")
    source = source_path.read_text(encoding="utf-8")
    return compile_source(
        source,
        source_name=source_path.name,
        output_dir=output_dir or source_path.parent / "build",
        class_name=class_name,
    )

def run_compiled(result: CompileResult, function: str | None = None, args: list[str] | None = None) -> subprocess.CompletedProcess[str]:
    java = shutil.which("java")
    if java is None:
        raise CompileFailure("не найден java. Установите JRE/JDK 8+ и добавьте java в PATH")
    command = [java, "-cp", str(result.output_dir), "FunnyRunner", result.class_name, function or "main"]
    if args:
        command.extend(args)
    return subprocess.run(command, text=True, capture_output=True)
