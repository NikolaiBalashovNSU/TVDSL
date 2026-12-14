
#!/usr/bin/env bash
set -u

if ! command -v spin >/dev/null 2>&1; then
    echo "Ошибка: Spin не найден."
    exit 1
fi

if ! command -v gcc >/dev/null 2>&1; then
    echo "Ошибка: GCC не найден."
    exit 1
fi

mkdir -p results/spin

properties=(
    safety_no_error
    safety_ack_returns_idle
    safety_idle_to_req
    liveness_request_gets_ack
)

# Генерируем проверяющую программу.
spin -a model_spin.pml > results/spin/generate.log 2>&1

if [ ! -f pan.c ]; then
    echo "Ошибка генерации pan.c:"
    cat results/spin/generate.log
    exit 1
fi

# Компилируем проверяющую программу.
gcc -O2 -o pan pan.c || exit 1

for property in "${properties[@]}"; do
    echo "=============================================="
    echo "Проверка свойства: $property"
    echo "=============================================="

    workdir="results/spin/$property"
    mkdir -p "$workdir"

    # Проверка без fairness.
    rm -f model_spin.pml.trail

    ./pan -a -N "$property" > "$workdir/pan.log" 2>&1

    if [ -f model_spin.pml.trail ]; then
        cp model_spin.pml.trail "$workdir/pan.trail"

        if [ "$property" = "liveness_request_gets_ack" ]; then
            spin -t -p -g model_spin.pml \
                > "$workdir/counterexample.txt" 2>&1
        fi
    fi

    # Проверка с weak fairness.
    rm -f model_spin.pml.trail

    ./pan -a -f -N "$property" > "$workdir/pan_fair.log" 2>&1

    if [ -f model_spin.pml.trail ]; then
        cp model_spin.pml.trail "$workdir/pan_fair.trail"
    fi

    echo "Результаты: $workdir"
done

echo "Проверки Spin завершены."
