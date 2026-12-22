#!/usr/bin/env bash
# Run on M5. No site content, connector settings or model defaults are changed.
set -euo pipefail
if [[ $# != 3 || $1 != --model || $2 != ollama/qwen2.5:0.5b ]]; then
    echo 'Usage: bash check.sh --model ollama/qwen2.5:0.5b title|excerpt' >&2
    exit 2
fi
case "$3" in
    title|excerpt) ability="ai/$3-generation" ;;
    *) echo 'Only title or excerpt is supported' >&2; exit 2 ;;
esac
[[ $(wp119 option get home) == http://127.0.0.1:18020 ]] || exit 1
# Read the registered WordPress instruction, not a post. Never execute the live provider.
instruction=$(wp119 eval '
    if (wp_get_environment_type() !== "development") { exit(1); }
    $a = wp_get_ability("'"$ability"'");
    if (!is_callable([$a, "get_system_instruction"])) { exit(1); }
    echo $a->get_system_instruction();
')
[[ -n $instruction && ${#instruction} -le 4096 ]] || exit 1
printf '%s' "$instruction" | ssh -T -F "$HOME/.ssh/npcink-119.conf" npcink-119 \
    "cd ~/npcink/ollama-smoke && bash run.sh --model $2 $ability"
