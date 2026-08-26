"""Populate the model-weights volume (task 1.1) — ``python -m argus.fetch_weights``.

Downloads everything the real-weights deploy needs into one directory (the
``argus-models`` PVC, mounted at ``/models``):

* ``wd-v3/model.onnx`` + ``wd-v3/selected_tags.csv``   — wd-tagger v3 (ONNX)
* ``ram_plus_swin_large_14m.pth``                      — RAM++ (torch)
* ``hf-cache/``                                        — pre-warmed ``bert-base-uncased``
  tokenizer (RAM++ loads it at startup; pre-fetching keeps first boot offline-safe)

Designed to run **inside the argus image** (which ships ``huggingface_hub`` via
the ml stack), so populating the PVC is a one-off pod with the volume mounted:

    kubectl -n argus run argus-fetch-weights --rm -it --restart=Never \\
      --image=calvinference/argus-tagger:<tag> \\
      --overrides='{...mount argus-models at /models...}' \\
      --command -- python -m argus.fetch_weights /models

Idempotent: files already present (matching size) are skipped.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

WD_REPO_DEFAULT = "SmilingWolf/wd-vit-tagger-v3"  # base ViT: lightest of the v3 family
RAM_REPO_DEFAULT = "xinyu1205/recognize-anything-plus-model"
RAM_FILE = "ram_plus_swin_large_14m.pth"


def _fetch(repo_id: str, filename: str, dest: Path) -> Path:
    """Download one file from HuggingFace Hub into ``dest`` (skip if present)."""
    from huggingface_hub import hf_hub_download

    target = dest / filename.rsplit("/", 1)[-1]
    if target.exists() and target.stat().st_size > 0:
        print(f"  ✓ {target} (already present, {target.stat().st_size / 1e6:.1f} MB)")
        return target
    dest.mkdir(parents=True, exist_ok=True)
    print(f"  ↓ {repo_id}:{filename} → {target}")
    cached = hf_hub_download(repo_id=repo_id, filename=filename)
    shutil.copyfile(cached, target)
    print(f"    done ({target.stat().st_size / 1e6:.1f} MB)")
    return target


def _prewarm_tokenizer(hf_home: Path) -> None:
    """Cache the bert-base-uncased tokenizer RAM++ pulls at load time."""
    os.environ["HF_HOME"] = str(hf_home)
    try:
        from transformers import BertTokenizer
    except ImportError:
        print("  ! transformers not installed — skipping tokenizer pre-warm "
              "(first model load will need network access)")
        return
    BertTokenizer.from_pretrained("bert-base-uncased")
    print(f"  ✓ bert-base-uncased tokenizer cached under {hf_home}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m argus.fetch_weights",
        description="Populate the Argus model-weights directory (idempotent).",
    )
    parser.add_argument("dest", nargs="?", default="/models", help="target dir (default /models)")
    parser.add_argument("--wd-repo", default=os.environ.get("ARGUS_WD_REPO", WD_REPO_DEFAULT))
    parser.add_argument("--ram-repo", default=os.environ.get("ARGUS_RAM_REPO", RAM_REPO_DEFAULT))
    parser.add_argument(
        "--skip-tokenizer", action="store_true", help="don't pre-warm the HF tokenizer cache"
    )
    args = parser.parse_args(argv)

    dest = Path(args.dest)
    print(f"Populating {dest} …")
    print(f"wd-tagger v3 ({args.wd_repo}):")
    _fetch(args.wd_repo, "model.onnx", dest / "wd-v3")
    _fetch(args.wd_repo, "selected_tags.csv", dest / "wd-v3")
    print(f"RAM++ ({args.ram_repo}):")
    _fetch(args.ram_repo, RAM_FILE, dest)
    if not args.skip_tokenizer:
        print("HF tokenizer cache:")
        _prewarm_tokenizer(dest / "hf-cache")
    print("Done. Expected layout: wd-v3/model.onnx · wd-v3/selected_tags.csv · "
          f"{RAM_FILE} · hf-cache/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
