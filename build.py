"""Build the web executable and optionally sign an update with an external key."""

import argparse
import base64
import json
import pathlib
import subprocess
import zipfile

parser = argparse.ArgumentParser()
parser.add_argument("--key", help="PEM signing key outside the source tree")
args = parser.parse_args()
root = pathlib.Path(__file__).resolve().parent
out = root / "dist"
out.mkdir(exist_ok=True)
path = out / "console.pyz"
with zipfile.ZipFile(path, "w") as z:
    for p in sorted((root / "app").iterdir()):
        if p.suffix in (".py", ".html", ".css", ".js") or p.name in ("VERSION", "wxpay.png", "alipay.png"):
            if p.is_symlink() or not p.is_file():
                raise SystemExit("Invalid app source")
            z.writestr(zipfile.ZipInfo(p.name), p.read_bytes(), zipfile.ZIP_DEFLATED)
if args.key:
    signature = subprocess.check_output(["openssl", "dgst", "-sha256", "-sign", args.key, path])
    bundle = {
        "signature": base64.b64encode(signature).decode(),
        "payload": base64.b64encode(path.read_bytes()).decode(),
    }
    (out / "update.json").write_text(json.dumps(bundle))
