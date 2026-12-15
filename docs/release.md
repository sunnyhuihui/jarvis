# 发布检查单

此仓库的 CI 只构建和测试，不会创建远端仓库、发布 Release 或上传 PyPI。

## 在干净检出中构建

```sh
npm --prefix web ci
npm --prefix web run build
uv sync --locked --no-editable --extra mcp --extra crypto
.venv/bin/ruff check jarvis tests scripts macos/*.py
.venv/bin/ruff format --check jarvis tests scripts macos/*.py
.venv/bin/python -m pytest -q
uv build --wheel
.venv/bin/python scripts/verify_wheel.py dist/*.whl
```

前端文件生成到 jarvis/static，Git 默认忽略它们。wheel 必须在前端构建之后生成。独立安装后应包含 index.html、客户端 JavaScript、CSS、图标和 THIRD_PARTY.md 和 LOBE_ICONS_LICENSE.txt。校验脚本会逐字节比对本次构建与包内文件，拒绝额外或过期资源。源码 ZIP 从审核过的 Git 版本导出即可。请在发布页明确区分源码与包含前端的 wheel。

## 验证新用户体验

- 在库外新建虚拟环境，安装 wheel，在非源码目录运行 `jarvis demo --open`，确认图谱和问答可用。退出后重新启动，示例应恢复初始状态。
- 另选空目录运行 `serve`，创建含双链的笔记、导入同一文件两次、提炼资料、比较冲突、恢复版本。用只读模式确认所有写接口拒绝写入。验证备份解压后的正文和原件。
- 在演示库进行一次自评并重新打开每日回顾，确认排期。记录偏好、修正事实并核对历史。恢复 ZIP 后确认复习计划也已恢复。
- 可选的真实中文检索测试需安装 `semantic` 扩展并设置 `JARVIS_TEST_BGE`。未配置时会跳过真实权重测试，详见[语义检索](semantic.md)。
- 在桌面和窄屏验证搜索、缩放、图谱跳转、键盘操作。用合成数据检查模型失效时是否回到原文。不使用真实账号、工作凭据或私人资料。
- 在临时用户目录用模拟客户端核对[连接流程](agents.md)，测试取消、无安装、配置冲突和不同权限。演示库和只读库只应返回示例，不能写入配置或测试模型。
- 以合成数据检查[知识整理](journal.md#让助手定时总结)的全量分页、跨日、重复提交、确认前原文变更与版本恢复，用模拟接口检查云端关闭、本机回退、引用失败以及密钥不落入库文件或备份。
- 用[治理演示](governance.md#三分钟体验)检查一键处理三条、整批撤销、引用变化后的问答暂停、操作历史的备份与还原。任务运行仅用模拟客户端，验证暂停后重启和跨范围拒绝。检查 `mcp` 三档工具数 7、10、14。
- 本机安装 `voice` 后可用合成录音和预先备好的离线模型验证转写。用合成中文图片、混合 PDF 检查页码和原句。权重、录音、用户词表与私人剪藏都不应进入分发文件。
- 逐项审查 Git 历史、作者信息、压缩包、截图、锁文件源及构建产物。排除私有路径、内部域名、访问令牌、真实笔记和附件。发布校验和，保留第三方许可证。
- 核对版本号、包名和产品名的可用性以及许可主体。当前 MIT 是仓库提供的开放许可方案，公开前应确认与计划中的商业授权模式一致。参阅 [OSI 的 MIT 文本](https://opensource.org/license/mit)。
- 若要提供付费服务，还需单独完成身份、权限、数据保留、加密与恢复、服务支持和计费验证。此版本不适合直接部署到公网。

## 桌面与恢复验收

在 macOS 上执行[桌面端构建及隐藏窗口测试](desktop.md)，给公开分发的版本补齐 Developer ID 签名和公证。桌面 ZIP 与 Python wheel 分开发行，核对版本一致。按[加密备份文档](encrypted.md)在临时库完成一次加密备份与恢复，核对错误口令和文件损坏均不会生成目标目录。
