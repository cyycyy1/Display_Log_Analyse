# Display Log Analyzer

从奇瑞 8155 主机日志提取主机零件号、屏参、各屏幕属性及信息变更记录，支持按时间范围筛选并在浏览器回放触摸轨迹。

## 开发运行

处理压缩包或压缩日志需要安装完整版 7-Zip。程序自动查找 Windows 默认安装目录（如 `C:\Program Files\7-Zip`）和 PATH 中的 7z.exe 及同目录的 7z.dll。普通文本日志可直接读取。

在仓库根目录执行以下命令。

```powershell
python -m pip install -r requirements.txt
python main.py
```

运行环境为 Windows，GUI 使用 PyQt5。可从界面选择日志文件、目录或支持的压缩包；轨迹和筛选数据写入 `output/`，运行日志写入 `logs/`。

## 测试

```powershell
python -B -m pytest -p no:cacheprovider -q
```

## 文档

- [当前架构与关键数据规则](docs/ARCHITECTURE.md)：主机适配、产品信息和触摸轨迹的数据规则。
- [发布说明](docs/RELEASE_README.md)：可执行程序的使用与打包注意事项。打包脚本会将其复制为发布目录中的 `README.md`。
- [开发规则](AGENTS.md)：修改代码时的约束与验证要求。

项目当前只面向奇瑞 8155。以后扩展其他项目时，通过主机配置下拉框手动选择，不启用自动识别或打分。
