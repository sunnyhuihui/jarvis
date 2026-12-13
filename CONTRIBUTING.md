# 参与开发

需要 Python 3.11+、uv、Node.js 24 和 npm。请使用独立临时知识库复现问题，不提交真实笔记、附件、凭证或本机路径。

```sh
npm --prefix web ci
npm --prefix web run build
uv sync --locked --extra mcp --extra crypto
.venv/bin/python -m jarvis.cli demo --open
```

后端直接从源码运行。修改客户端后重新运行构建并刷新页面。前端不依赖独立的开发代理。生产安装使用包含静态资源的 wheel，详见[发布检查单](docs/release.md)。

```sh
.venv/bin/python -m pytest -q
.venv/bin/ruff check jarvis tests
.venv/bin/ruff format --check jarvis tests
npm --prefix web run check
```

新增行为请附上隔离测试。更改存储格式时，请验证旧文件、历史版本与并发更新。客户端更改请提供仅包含演示库的桌面和窄屏截图。问题报告请说明操作系统、Python 版本、复现步骤、预期和实际结果。安全问题参见 [SECURITY.md](SECURITY.md)。
