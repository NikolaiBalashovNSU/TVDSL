#!/usr/bin/env python3
from __future__ import annotations
import argparse
import sys
from funny_compiler.compiler import compile_file, run_compiled, CompileFailure

def main() -> int:
    parser = argparse.ArgumentParser(description="Компилятор Funny -> JVM .class")
    parser.add_argument("source", help="исходный файл .funny")
    parser.add_argument("-o", "--output", default="build", help="каталог для .class (по умолчанию build)")
    parser.add_argument("--class-name", help="имя генерируемого JVM-класса")
    parser.add_argument("--run", action="store_true", help="запустить скомпилированный класс")
    parser.add_argument("--call", help="имя Funny-функции для запуска (по умолчанию main)")
    parser.add_argument("--args", nargs="*", default=[], help="аргументы int, bool или массив вида 1,2,3")
    ns = parser.parse_args()

    try:
        result = compile_file(ns.source, output_dir=ns.output, class_name=ns.class_name)
        print(f"Сгенерирован JVM-класс: {result.class_file}")
        print(f"Backend: {result.emitter}")
        print(f"TAC: {result.ir_file}")
        if ns.run:
            proc = run_compiled(result, ns.call, ns.args)
            if proc.stdout:
                print(proc.stdout, end="")
            if proc.stderr:
                print(proc.stderr, end="", file=sys.stderr)
            return proc.returncode
        return 0
    except CompileFailure as exc:
        print(exc, file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
