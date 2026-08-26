# Populating the model-weights PVC (task 1.1)

The real-weights deploy needs `argus-models` (local-path PVC, mounted at `/models`)
populated with ~2 GB. The argus image carries its own fetcher (`huggingface_hub`
ships with the ml stack), so population is a **one-off pod with the PVC mounted**
— run on the node the PVC should bind to (local-path binds where the first
consumer schedules; see the chart notes).

```bash
kubectl -n argus run argus-fetch-weights --rm -i --restart=Never \
  --image=calvinference/argus-tagger:<tag> \
  --overrides='
{
  "spec": {
    "containers": [{
      "name": "fetch",
      "image": "calvinference/argus-tagger:<tag>",
      "command": ["python", "-m", "argus.fetch_weights", "/models"],
      "volumeMounts": [{"name": "models", "mountPath": "/models"}]
    }],
    "volumes": [{"name": "models", "persistentVolumeClaim": {"claimName": "argus-models"}}],
    "restartPolicy": "Never"
  }
}'
```

What it fetches (idempotent — reruns skip existing files):

| Path on the PVC | Source |
|---|---|
| `wd-v3/model.onnx` + `wd-v3/selected_tags.csv` | `SmilingWolf/wd-vit-tagger-v3` (repo/filenames verified) |
| `ram_plus_swin_large_14m.pth` | `xinyu1205/recognize-anything-plus-model` |
| `hf-cache/` | pre-warmed `bert-base-uncased` tokenizer (RAM++ loads it at startup — pre-warming keeps first boot offline-safe) |

Repo overrides: `--wd-repo` / `--ram-repo` flags or `ARGUS_WD_REPO` / `ARGUS_RAM_REPO`
env (e.g. to switch to the convnext/swinv2 wd variant). `--skip-tokenizer` skips the
cache pre-warm. Set `HF_TOKEN` if Hub rate limits bite.

After population, the deploy flips `stubModels: false` (chart restores real resources)
and `/health/ready` goes true once both models are warm — the first real run doubles
as the on-target latency check (`spikes/ram_plus_latency.py` for the standalone number).
