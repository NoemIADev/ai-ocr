#!/bin/bash
# Lecture seule : à lancer après la fin du test, avant de recréer le conteneur.
set -euo pipefail

CONTAINER="${1:-ai-ocr-test-$(id -un)}"
COMPOSE_CAPTURE="${2:-}"
OUTPUT_DIR="$(mktemp -d /tmp/ai-ocr-output.XXXXXX)"
MARKERS='FIN PRINT DOCUMENT 24|DEBUT PRINT DOCUMENT 43|FIN PRINT DOCUMENT 43|FIN NORMALE'

printf 'Diagnostic conservé dans %s\n' "$OUTPUT_DIR"
docker compose version > "$OUTPUT_DIR/versions.txt"
docker version --format 'Client={{.Client.Version}} Server={{.Server.Version}}' >> "$OUTPUT_DIR/versions.txt"
docker inspect "$CONTAINER" --format 'Container={{.Id}}
Tty={{.Config.Tty}} OpenStdin={{.Config.OpenStdin}}
LogConfig={{json .HostConfig.LogConfig}}
State={{json .State}}
Entrypoint={{json .Config.Entrypoint}} Cmd={{json .Config.Cmd}}' > "$OUTPUT_DIR/inspect.txt"
cat "$OUTPUT_DIR/inspect.txt"

if [ "$(docker inspect "$CONTAINER" --format '{{.State.Running}}')" != false ]; then
    printf 'Le conteneur tourne encore : relancer ce diagnostic après sa fin.\n' >&2
    exit 1
fi

if ! docker logs "$CONTAINER" > "$OUTPUT_DIR/docker.log" 2>&1; then
    printf 'Échec de docker logs : consulter %s/docker.log\n' "$OUTPUT_DIR" >&2
    exit 1
fi

printf '\nMarqueurs conservés par Docker :\n'
grep -nE "$MARKERS" "$OUTPUT_DIR/docker.log" || true
printf '\nTaille du journal Docker (octets) :\n'
wc -c < "$OUTPUT_DIR/docker.log"

if [ -n "$COMPOSE_CAPTURE" ]; then
    cp -- "$COMPOSE_CAPTURE" "$OUTPUT_DIR/compose.log"
    printf '\nMarqueurs capturés depuis Compose :\n'
    grep -nE "$MARKERS" "$OUTPUT_DIR/compose.log" || true
fi

printf '\nComparer les marqueurs pour cette même exécution ; les préfixes Compose diffèrent.\n'
printf 'Une absence de marqueur ne prouve pas, seule, un arrêt Python à cet endroit.\n'
