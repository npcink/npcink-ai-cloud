#!/bin/bash
set -euo pipefail
cd "$HOME/npcink/ollama-smoke"
[[ $(id -un) == dxy && -f ../.p2-cdb94abe.lock ]]
instruction=
ready=no
if (( $# )); then
    [[ $# == 3 && $1 == --model && $2 == ollama/qwen2.5:0.5b &&
       ( $3 == ai/title-generation || $3 == ai/excerpt-generation ) ]] || exit 2
    instruction=$(head -c 16385)
    [[ -n $instruction && ${#instruction} -le 4096 ]] || exit 2
fi
sha256sum -c --status <<'SHA'
f1098d868786b1c5fa08e0bf77158c576fc3e2b1b3a1f09c96ca2be3c888cc02  connector/fixture.py
a8b0c51577010a279d933d14c2a8ab4b268079d44c5c8830c0a93900f1827c67  models/manifests/registry.ollama.ai/library/qwen2.5/0.5b
SHA
exec 9<../.p2-cdb94abe.lock
flock -n 9 || { echo busy; exit 1; }
d(){ docker --context rootless "$@"; }
check(){ python3 -B -c 'import gate,sys; b=gate.budget(); print(b); sys.exit(0 if "api" in b["fits"] else 1)'; }
check
api=sha256:64728b474f4d99619f3657078b2432640c2edb77e4d061c55759c32fc1a01d9a
base=sha256:b7a9b0eaed2b0e14cd5726c0a8fa13dbd088ffea7092edfe49bcdb4a57ce2da7
if (( $# )); then
    api=sha256:89bc9efc4c306d40a7020ca88d2dc70b6c0a2574be85c8b61cad6cb238ae47c1
fi
safe=(--rm --pull never --read-only --cap-drop ALL --security-opt no-new-privileges
      --pids-limit 135 --tmpfs /tmp:rw,nosuid,nodev,size=128m)
id=$(d run -d "${safe[@]}" --name npcink-ollama-smoke --network none \
    --cpus 1 --memory 2g --memory-swap 2g --user 65534:65534 \
    -v "$PWD/cpu:/opt/cpu:ro" --tmpfs /models:rw,size=8m,mode=1777 -v "$PWD/models:/seed:ro" \
    -e OLLAMA_NOPRUNE=1 -e LLAMA_ARG_THREADS=1 -e LLAMA_ARG_THREADS_BATCH=1 \
    -e LLAMA_ARG_THREADS_HTTP=2 -e GOMAXPROCS=1 -e OMP_NUM_THREADS=1 \
    -e HOME=/tmp -e OLLAMA_MODELS=/models -e OLLAMA_NO_CLOUD=1 \
    -e OLLAMA_HOST=127.0.0.1:11434 -e OLLAMA_CONTEXT_LENGTH=2048 \
    -e OLLAMA_NUM_PARALLEL=1 -e OLLAMA_KEEP_ALIVE=1m \
    -e LD_LIBRARY_PATH=/opt/cpu/lib:/opt/cpu/lib/ollama "$base" /bin/sh -ec '
        cp -r /seed/manifests /models/
        ln -s /seed/blobs /models/blobs
        exec /usr/bin/timeout -k 3 70 /opt/cpu/bin/ollama serve')
cleanup(){ d stop -t 2 "$id" >/dev/null || true; check; }
trap cleanup EXIT
sleep 1
for i in {1..3}; do
    if d exec "$id" /opt/cpu/bin/ollama list | grep -F 'qwen2.5:0.5b' | grep -F a8b0c5157701; then
        ready=yes
        break
    fi
    sleep .4
done
test "${ready:-}" = yes
selection=("${@:2}")
probe(){
    d run -i "${safe[@]}" --network "$1" --memory 768m --cpus 0.75 \
        --entrypoint python -e PYTHONPATH=/app -v "$PWD/connector:/probe:ro" \
        "$api" -B -u /probe/connector.py "$2" "${selection[@]}" <<<"${instruction:-}"
}
probe container:"$id" up || { d logs "$id" 2>&1|grep -Ei 'failed|not found|n_threads'|tail -12; exit 1; }
d logs "$id" 2>&1 |grep "n_threads =" |cut -c1-105
d exec "$id" /opt/cpu/bin/ollama ps
cleanup; trap - EXIT
probe none down </dev/null
check
