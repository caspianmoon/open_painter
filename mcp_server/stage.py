"""Export the declarative tool schema. The public service receives no engine code."""

import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PUBLIC = ("__init__.py", "requirements.txt", "server.py", "index.html", "tools.json")


def manifest():
    sys.path.insert(0, str(ROOT / "src"))
    from open_painter.studio.recipe import SCHEMA

    return json.dumps(SCHEMA, indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    if sys.argv[1:] == ["--schema"]:
        (HERE / "tools.json").write_text(manifest())
    else:
        dest = Path(sys.argv[1])
        if (HERE / "tools.json").read_text() != manifest():
            raise SystemExit("Tool schema changed. Run mcp_server/stage.py --schema first.")
        dest.mkdir(exist_ok=False)
        for name in ("Dockerfile", "railway.toml"):
            shutil.copy(HERE / name, dest)
        shutil.copy(ROOT / "LICENSE", dest)
        (dest / HERE.name).mkdir()
        for name in PUBLIC:
            shutil.copy(HERE / name, dest / HERE.name)
        print(dest.resolve())
