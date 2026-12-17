"""用本机 7-Zip 生成测试用的 7z 包。"""

from pathlib import Path
import subprocess
import tempfile

from utils.seven_zip import executable


def write_7z(path, members):
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        for name, content in members:
            target = Path(directory) / name
            if content is None:
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content.encode() if isinstance(content, str) else content)
        subprocess.run(
            [executable(), "a", "-t7z", path.absolute(), "*"],
            cwd=directory, check=True, capture_output=True,
        )
    return path
