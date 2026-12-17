import os
import shutil
import subprocess
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from utils.paths import app_root, resource_root
from utils.log_streams import open_log_binary
from urllib.parse import urlparse, quote
from parsers.touch.protocol_registry import TouchProtocolRegistry
from services.touch_trace_lines import trace_line, line_datetime
from core.host_adapter import HostAdapterRegistry


class TouchTraceGenerator:
    """为触摸轨迹播放器提取原始报点，保留日志顺序。由外部工具或本地网页解析和回放。"""

    _servers = {}

    # 只筛选原始日志行，手指编号、坐标和动作由网页解析。
    RAW_LINE_FILTERS = {
        protocol_id: adapter.needles
        for protocol_id, adapter in TouchProtocolRegistry._adapters.items()
    }

    def __init__(self, output_dir="output", adapter=None):
        # 未显式指定适配器时沿用奇瑞 8155 格式。
        self.adapter = adapter or HostAdapterRegistry.get("chery_icc2_8155")
        self.base_dir = resource_root()
        self.app_dir = app_root()
        self.output_dir = (
            (self.app_dir / output_dir).resolve()
            if not Path(output_dir).is_absolute()
            else Path(output_dir).resolve()
        )
        self.output_dir.mkdir(parents=True, exist_ok=True)

    # 与原始日志数据集共用行首时间解析规则。
    _line_datetime = staticmethod(line_datetime)

    def extract_touch_lines(self, files, host_type, output_path=None, time_start=None, time_end=None):
        """按照传入顺序读取日志并提取原始报点，仅统一行首尾空白和换行。"""
        files = [Path(f) for f in files if Path(f).is_file()]
        if not files:
            raise ValueError("没有可供触摸轨迹提取的日志文件")

        output = Path(output_path) if output_path else self.output_dir / f"touch_input_{host_type}.txt"
        output.parent.mkdir(parents=True, exist_ok=True)

        matched = 0
        use_time = time_start is not None and time_end is not None
        started = not use_time
        ended = False

        with output.open("wb") as out:
            for path in files:
                if ended:
                    break
                try:
                    # 压缩日志交给 7-Zip，无扩展名的 QNX 日志直接读取。
                    with open_log_binary(path) as fp:
                        for raw_line in fp:
                            dt = self._line_datetime(raw_line) if use_time else None

                            if use_time and not started:
                                # 从原始日志顺序中找到第一条 >= 开始时间。
                                # 没有时间戳的行无法定位，继续扫描。
                                if dt is None or dt < time_start:
                                    continue
                                started = True

                            # 一旦进入时间范围，后续按日志原始顺序保留。
                            # 中间即使时间戳回退到 1970/2000/2025 等，也不丢弃。
                            # 「哪些行算报点、算的话怎么改写」由 trace_line 统一定义，
                            # 分析阶段产出同一份文件时调用的是同一个函数。
                            emitted = trace_line(raw_line, host_type, self.adapter)
                            if emitted is not None:
                                out.write(emitted)
                                matched += 1

                            # 到达结束点后，当前记录所属日志顺序位置也算在范围内，
                            # 然后立即停止，不再读取后面的日志。
                            if use_time and started and dt is not None and dt >= time_end:
                                ended = True
                                break
                except Exception as exc:
                    raise RuntimeError(f"提取触摸报点失败: {path}: {exc}") from exc

        if use_time and not started:
            # 没有进入指定时间范围时，保持原有“没有找到报点”的错误语义。
            pass

        if matched == 0:
            try:
                output.unlink()
            except OSError:
                pass
            raise ValueError(
                f"没有找到 {host_type} 对应的触摸原始报点，请确认主机类型和日志内容是否匹配"
            )
        return output, matched

    def _open_url(self, url):
        """内置播放器通过 Windows 默认浏览器打开本地地址。"""
        url = str(url)

        # 先尝试 Python 标准库提供的浏览器接口。
        try:
            if webbrowser.open_new_tab(url):
                return True
        except Exception:
            pass

        # 标准库打开失败时调用 Windows 默认程序。
        if os.name == "nt":
            try:
                os.startfile(url)  # type: ignore[attr-defined]
                return True
            except Exception:
                pass
            try:
                subprocess.Popen(
                    ["cmd.exe", "/c", "start", "", url],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                return True
            except Exception:
                pass

        return False

    def _copy_assets(self):
        shutil.copytree(self.base_dir / "js", self.output_dir / "js", dirs_exist_ok=True)
        shutil.copytree(self.base_dir / "css", self.output_dir / "css", dirs_exist_ok=True)

    def _ensure_server(self):
        key = str(self.output_dir.resolve())
        if key in self._servers:
            return self._servers[key]
        root = self.output_dir.resolve()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                req = urlparse(self.path)
                # 兼容旧的启动 URL：/touch_trace.html 与根路径都指向当前最新入口。
                # 最新网页包实际入口文件名为“触摸轨迹.html”，之前这里直接拼
                # /touch_trace.html 会造成浏览器拿到 HTTP 404。
                req_path = req.path
                if req_path in ("", "/", "/touch_trace.html", "/touch_trace.htm"):
                    rel = "触摸轨迹.html"
                else:
                    rel = req_path.lstrip("/")
                target = (root / rel).resolve()
                if root not in target.parents and target != root:
                    self.send_response(403)
                    self.end_headers()
                    return
                if not target.is_file():
                    self.send_response(404)
                    self.end_headers()
                    return
                ext = target.suffix.lower()
                mime = {
                    ".html": "text/html; charset=utf-8",
                    ".htm": "text/html; charset=utf-8",
                    ".js": "text/javascript; charset=utf-8",
                    ".css": "text/css; charset=utf-8",
                    ".txt": "text/plain; charset=utf-8",
                    ".json": "application/json; charset=utf-8",
                }.get(ext, "application/octet-stream")
                data = target.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_args):
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self._servers[key] = srv
        return srv

    def _find_web_exe(self, configured=None):
        candidates = []
        if configured:
            candidates.append(Path(configured))
        candidates.extend(
            [
                self.app_dir / "触摸轨迹工具.exe",
                self.app_dir / "tools" / "触摸轨迹工具.exe",
                self.app_dir.parent / "触摸轨迹工具.exe",
            ]
        )
        for p in candidates:
            if p and p.is_file():
                return p.resolve()
        return None

    def _launch_web_exe(self, exe, input_file, host_type, tz):
        """通过约定的命令行参数启动独立轨迹工具，由它管理本地服务和浏览器。"""
        base = str(exe.parent.resolve())
        cmd = [
            str(exe.resolve()),
            str(Path(input_file).resolve()),
            "--type", str(host_type),
            "--tz", str(tz),
        ]
        creationflags = 0
        if os.name == "nt":
            creationflags = (
                getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            )
        try:
            proc = subprocess.Popen(
                cmd, cwd=base, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                close_fds=True, creationflags=creationflags,
            )
        except OSError as exc:
            raise RuntimeError(
                "无法启动触摸轨迹工具.exe\n"
                f"路径：{exe.resolve()}\n"
                f"错误：{exc}"
            ) from exc

        # 独立工具自行打开网页，此处无需等待端口或重复打开。
        return (
            " ".join(f'"{x}"' if " " in x else x for x in cmd),
            "",
            None,
        )

    def generate_sources(
        self,
        files,
        host_type,
        tz=8,
        template="templates/touch_trace.html",
        web_executable=None,
        time_start=None, time_end=None, adapter=None,
        prebuilt_input=None,
    ):
        """优先复用已有报点文件，缺失时按时间范围提取。独立工具不可用时启动本地网页。提取失败会抛出异常，打开失败则保留文件路径、匹配数和错误信息。"""
        if adapter is not None:
            self.adapter = adapter
        if prebuilt_input is not None:
            input_file, matched = prebuilt_input
            input_file = Path(input_file)
        else:
            input_file, matched = self.extract_touch_lines(
                files, host_type, time_start=time_start, time_end=time_end
            )

        exe = self._find_web_exe(web_executable)
        if exe:
            try:
                command, url, port = self._launch_web_exe(exe, input_file, host_type, tz)
                launch_error = None
            except RuntimeError as exc:
                command, url, port = None, None, None
                launch_error = str(exc)
            return {
                "mode": "exe",
                "path": input_file,
                "matched": matched,
                "host_type": host_type,
                "command": command,
                "url": url or None,
                "port": port,
                "opened": launch_error is None,
                "launch_error": launch_error,
            }

        template_path = Path(template)
        if not template_path.is_absolute():
            template_path = self.base_dir / template_path
        if not template_path.is_file():
            raise FileNotFoundError(f"网页模板不存在: {template_path}")

        html = template_path.read_text(encoding="utf-8", errors="ignore")
        out_html = self.output_dir / "触摸轨迹.html"
        out_html.write_text(html, encoding="utf-8")
        self._copy_assets()

        # 保证原始报点文件位于本地服务的根目录中，复制时保留文件内容。
        served_input = self.output_dir / input_file.name
        if input_file.resolve() != served_input.resolve():
            shutil.copy2(input_file, served_input)

        srv = self._ensure_server()
        from urllib.parse import quote
        # 使用当前网页的真实入口文件名。/touch_trace.html 也由服务器兼容映射，
        # 这里直接打开根路径最稳妥，避免入口文件名变化再次导致 404。
        url = (
            f"http://127.0.0.1:{srv.server_port}/"
            f"?log=/{quote(served_input.name)}&type={quote(str(host_type))}&tz={quote(str(tz))}"
        )
        opened = self._open_url(url)
        return {
            "mode": "http",
            "path": served_input,
            "matched": matched,
            "host_type": host_type,
            "url": url,
            "opened": opened,
            "launch_error": None if opened else f"无法自动打开网页，请手动打开：{url}",
        }
