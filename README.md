# comfy-workflow-tidy

comfy-workflow-tidy rewrites a ComfyUI workflow JSON file so the same graph saves as the same bytes. It sorts nodes, links, and groups, drops the canvas viewport, rounds positions to whole pixels, removes links that point at missing nodes, and reduces a machine path to its file name.

It runs locally. It does not phone home, and it has no runtime dependencies.

The default pass does not remove prompts, seeds, or credentials. `--share` is the extra pass to use before publishing a workflow. It redacts emails, credential-shaped strings, userinfo in URLs, and embedded blobs. The report names the JSON path and the kind. It does not print the removed text.

## Install

Python 3.10 or newer.

```bash
git clone https://github.com/Deconstruct2021/comfy-workflow-tidy.git
cd comfy-workflow-tidy
python -m pip install .
```

On Windows, `py -m pip install .` works the same way. After install, `comfy-tidy` is available when Python's script directory is on `PATH`. `python -m comfy_workflow_tidy` always works.

## Usage

```bash
comfy-tidy examples/messy-ui.json -o tidy.json
comfy-tidy workflow.json --check
comfy-tidy workflow.json --share --in-place
```

`--check` writes nothing. It exits 1 when the file would change. `--keep-paths` leaves absolute paths alone. `--share` still reduces them.

The tidied workflow goes to stdout, or to `-o`, or back to the file with `--in-place`. The summary goes to stderr. `--json` makes that summary JSON. `--quiet` drops it.

### Exit codes

| Code | Meaning |
| --- | --- |
| 0 | The workflow was tidied, or `--check` found nothing to change |
| 1 | `--check` found changes |
| 64 | The command line, the file, or the JSON could not be used |

## Sample

This is the real summary for `examples/messy-ui.json`. The input is synthetic: node 3 is stored before node 1, positions are fractional, a viewport is set, one link points at a missing node, and the checkpoint widget is `C:/models/model.safetensors`.

```text
comfy-workflow-tidy 0.1.0
Format: ui
Changed: yes

Positions rounded: 4
Orphan links removed: 1
  $.links[id=7]
Dangling link ids cleared: 1
  $.nodes[1].outputs[0].links
Viewport state removed: 1
  $.extra.ds
Paths reduced to a file name: 1
  $.nodes[0].widgets_values[0]

Share redaction is off. Pass --share to redact emails, credentials, URL userinfo, and embedded blobs.
```

The tidied workflow is `examples/tidy-ui.json`. Node 1 comes before node 3. The checkpoint widget is `model.safetensors`. The viewport and the orphan link are gone. `prompt text` is unchanged.

## What it changes

- UI workflows (`nodes` and `links`) and API prompts (every value has `class_type`). A file that holds both under `workflow` and `prompt` is tidied as one document. A nested object with the same shape, such as a subgraph, is tidied too.
- Nodes, links, and groups are sorted by id. Object keys are written in a fixed order. Arrays such as `widgets_values` keep their order.
- `pos`, `size`, and group `bounding` are rounded to the nearest integer. A half rounds away from zero, so `10.5` becomes `11` and `-1.5` becomes `-2`. Widget numbers such as a cfg of `7.5` are not rounded.
- `extra.ds` (the canvas viewport) is removed. Other `extra` keys stay.
- A link whose endpoints are not in the graph is removed. A leftover link id on an input becomes null. A leftover id in an output `links` list is dropped.
- A value that is entirely an absolute path, a UNC path, or a `~/` path becomes the final file name. A relative path such as `loras/model.safetensors` stays. A prompt that only mentions a path stays.

## Share redaction

`--share` still reduces paths, including when `--keep-paths` is also set. It also replaces:

- an email address with `<redacted-email>`
- a credential-shaped token with `<redacted>`
- userinfo in a URL, leaving the scheme and host
- a `data:` base64 value, or a long base64 string, with `<redacted-blob>`

A prompt that does not match those shapes is left as it is. The check can miss a secret that does not look like one, and it can rewrite a sentence that does. Object keys are not rewritten. The summary still hides a credential-shaped key instead of printing it.

## Privacy

Examples, tests, and docs in this repository use generic names (`prompt text`, `model.safetensors`). Do not add machine names, personal paths, real prompts, model lists, or email addresses. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Limitations

- JSON files only. PNG and WebP metadata are not read.
- Muted, bypassed, and reroute nodes stay.
- Node ids, and the links that are still valid, are not renumbered.
- An absolute path keeps only the final name, so a model subfolder on a drive letter is dropped. A relative subfolder is kept.
- A path is reduced only when the whole value is that path.
- The whole file is loaded into memory.
- This does not check that the graph will run.

## Roadmap

- Read the workflow JSON stored in a PNG
- Optional removal of reroute nodes
- An optional models root, so an absolute path can become a relative subfolder instead of a bare file name

## Development

```bash
python -m pip install -e ".[dev]"
python -m pytest
```

Continuous integration runs that test on Windows, macOS, and Linux, on Python 3.10 and 3.12.

## License

MIT. Copyright (c) 2026 Deconstruct. See [LICENSE](LICENSE).
