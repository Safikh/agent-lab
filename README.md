# agent-lab

Self-contained, deterministic experiments, counterexamples, and verification harnesses for multi-step AI agents — zero LLM-judge handwaving.

Each directory under `probes/` isolates a single verifiable claim with a runnable kernel, measured baseline comparison, and reproducible test command. Experiments that graduate with sustained external adoption spin out into standalone repositories.

## Probes

_No public probes published yet._

## Quickstart

```bash
python3 -m venv .venv && .venv/bin/pip install pytest hypothesis
.venv/bin/pytest -v probes/*/kernel/test_*.py
```

## License

MIT © 2026 Safiuddin Khaja
