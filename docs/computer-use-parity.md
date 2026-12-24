# Computer use: paridad con CUA abiertos

## Qué se integró

- **Percepción** (`tools/computer_use/perception.py`): AT-SPI + OmniParser v2
  (`computer_use.omniparser_url`) + tesseract OCR, fusionados con dedup por IoU.
- **Grounding** (`plugins/grounding/`): providers intercambiables. El incluido
  `openai_compatible` sirve para OpenCUA, UI-TARS o Qwen-VL servidos con vLLM
  o cualquier endpoint `/chat/completions` con imágenes.
- **Bucle**: verificación por diff de pantalla, reflexión tras acciones sin
  cambio, presupuesto de reintentos por estrategia y split planner/worker
  opcional (`computer_use.planner_worker`).

## Configuración mínima para grounding

```yaml
computer_use:
  grounding:
    provider: openai_compatible
    model: xlangai/OpenCUA-7B
    base_url: http://127.0.0.1:8000/v1
    api_key_env: ""        # o el nombre de la variable con la clave
    auto: true             # find/click consultan el modelo si el árbol falla
  planner_worker:
    enabled: false         # true → worker separado para resolver targets
    worker: openai_compatible
  omniparser_url: ""       # http://127.0.0.1:8000 si se usa OmniParser v2
```

Servir el modelo, por ejemplo:

```bash
vllm serve xlangai/OpenCUA-7B --trust-remote-code --served-model-name opencua-7b \
  --host 127.0.0.1 --port 8000
```

## Evaluación

### Contrato del harness (CI, sin escritorio)
```bash
scripts/run_tests.sh tests/test_computer_use_session_fixes.py tests/computer_use/
scripts/perf-baseline.py --tag cu
python scripts/computer_use_eval.py --json /tmp/cu_eval.json
```
Mide comandos, verificación, errores y manejo de elementos con un escritorio
falso. No mide grounding visual.

### Offline estilo AgentNetBench (CI, sin VM)
```bash
python scripts/computer_use_osworld.py --json /tmp/cu_offline.json
```

### OSWorld real (requiere VM)
```bash
git clone https://github.com/xlang-ai/OSWorld "$HOME/Projects/OSWorld"
cd "$HOME/Projects/OSWorld" && bash setup.sh        # sigue el README upstream
export ALICE_OSWORLD_DIR="$HOME/Projects/OSWorld"
cd "$HOME/Projects/alice-agent"
python scripts/computer_use_osworld.py --osworld --tasks 20 \
  --json /tmp/cu_osworld.json
```

El script delega en el runner de OSWorld (mismo benchmark, 100 pasos) e informa
de que no hay checkout/VM cuando falta. Compara siempre la **misma versión** de
OSWorld: 1.0, Verified y 2.0 no son intercambiables; indica pasos y best-of-N.

## Línea base y objetivo

- Antes de integrar percepción: `capture ax` devolvía 2 elementos en una app
  Electron real; hoy devuelve ~121 con OCR.
- `capture vision`: ~20 s con error → ~0,25 s con imagen.
- Objetivo de paridad medible: acercarse al rango 26-35% de OSWorld-Verified
  que logran OpenCUA-7B/32B con un harness equivalente; el número exacto
  depende del modelo y del VM, y debe medirse con el comando anterior.

## Licencias citadas

OpenCUA MIT · Agent-S Apache-2.0 · UI-TARS Apache-2.0 · OmniParser CC-BY-4.0
(código) y MIT (pesos de iconos) · OSWorld Apache-2.0.
