# Contributing

Thanks for helping improve comfy-workflow-tidy. It rewrites workflow JSON on the machine it is run on. It does not phone home.

## Setup

Python 3.10 or newer is required. From a checkout:

```bash
python -m pip install -e ".[dev]"
python -m pytest
```

Runtime dependencies stay empty. Tests use pytest. Do not add a network client, a paid API, or telemetry.

## What a change should keep

- The summary names a JSON path and a kind. It does not print the text it removed.
- `--check` writes nothing.
- Node ids and links that are still valid stay as they are.
- Array order inside `widgets_values` stays as it is. Object key order may change.
- Widget numbers such as a cfg of `7.5` are not rounded. Positions are.
- `needs` prints base names, node ids, and field names. It does not print a directory.
- A PNG copy is a different path from the input. `--in-place` does not replace a PNG.

The core class list is `src/comfy_workflow_tidy/core_nodes.txt`. Add one built-in class name per line when it should stop showing up as custom.

## Do not put private material in the tree

No machine names, hardware notes, internal project or tool names, real prompts, model lists, personal paths, emails, or other personal details in code, tests, fixtures, docs, or commit messages. Examples stay generic (`prompt text`, `model.safetensors`). The author line is `Deconstruct`.

Credential fixtures are built in the test by joining a short prefix to a filler, so the repository never contains a token. Do not paste a real key, even a revoked one.

## Pull requests

Include a test that fails before the change and passes after it. If the README sample changes, regenerate it from `examples/messy-ui.json` and paste the new report.

Run `python -m pytest` before opening the pull request.
