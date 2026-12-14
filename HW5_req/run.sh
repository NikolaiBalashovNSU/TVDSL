#!/usr/bin/env bash
set -u

mkdir -p results

if ! command -v NuSMV >/dev/null 2>&1; then
    echo "Ошибка: NuSMV не найден. Установите NuSMV и добавьте его в PATH."
    exit 1
fi

echo "Запуск NuSMV..."
NuSMV model.smv 2>&1 | tee results/nusmv.log
status=${PIPESTATUS[0]}

if [ "$status" -ne 0 ]; then
    echo "NuSMV завершился с кодом $status"
    exit "$status"
fi

echo "Результат сохранён в results/nusmv.log"
