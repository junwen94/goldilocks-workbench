"""Writes a float32 copy of a MACE checkpoint (workbench plan, "S5 aiida-mlip with MACE").

MPS cannot hold float64, and MACE-MP-0's checkpoints store float64 tensors, which mace-torch 0.3.12 loads straight
onto the device it is given, so MPS needs a float32 copy. Runs in the separate janus environment's own Python. The
checkpoint is a pickled torch module, so the caller checks its sha256 before this loads it.
Usage: <janus env>/bin/python s5_float32.py SOURCE TARGET
"""

import sys

import torch  # type: ignore[import-not-found,unused-ignore]


def main() -> None:
    source, target = sys.argv[1], sys.argv[2]
    model = torch.load(source, map_location="cpu", weights_only=False)
    before = sorted({str(p.dtype) for p in model.parameters()})
    model = model.float()
    torch.save(model, target)
    print({"before": before, "after": sorted({str(p.dtype) for p in model.parameters()})})


if __name__ == "__main__":
    main()
