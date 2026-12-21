# 发布检查单

此仓库的 CI 只构建和测试，不会创建远端仓库、发布 Release 或上传 PyPI。

## 在干净检出中构建

```sh
npm --prefix web ci
npm --prefix web test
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

- 用 `jarvis inspect` 和「智能整理 → 深度检查」对照两份虚构冲突，验证保留、合并、撤销，以及原文或下游引用变化后的拦截。执行 `jarvis image-model` 验证未安装状态不会触发下载。
- 在资料库多选示例文档，核实本地对照值与历史定位。修改已关联图片的图注，确认图谱与新回答不再展示旧版，且能在「资料待核对」恢复关联。额外配置 `JARVIS_TEST_CLIP` 为已验证的 Chinese-CLIP 模型目录，可运行 `tests/test_library.py` 中的真实无字图片检索。

- [图片与文件问答](multimodal.md)使用合成海报、CSV 和扫描件。验证选择、拖放、粘贴、取消外发、核对文字、停答恢复、引用定位、历史复用、资料另存及删除会话。模拟视觉客户端，检查服务不主动发送历史附件和知识库图片。
- 在本机 WebKit 与浏览器验证单排工具栏、菜单、窄屏、外链图片确认、卡片预览与下载。用含脚本、外链和表单的 HTML 检查是否有意外网络请求。只读和演示允许内存中的临时附件，但不得改库或创建会话历史。

- 在库外新建虚拟环境，安装 wheel，在非源码目录运行 `jarvis demo --open`，确认图谱和问答可用。退出后重新启动，示例应恢复初始状态。
- 另选空目录运行 `serve`，创建含双链的笔记、导入同一文件两次、提炼资料、比较冲突、恢复版本。用只读模式确认所有写接口拒绝写入。验证备份解压后的正文和原件。
- 在演示库进行一次自评并重新打开每日回顾，确认排期。记录偏好、修正事实并核对历史。恢复 ZIP 后确认复习计划也已恢复。
- 可选的真实中文检索测试需安装 `semantic` 扩展并设置 `JARVIS_TEST_BGE`。未配置时会跳过真实权重测试，详见[语义检索](semantic.md)。
- 在桌面和窄屏验证搜索、缩放、图谱跳转、键盘操作。用合成数据检查模型失效时是否回到原文。不使用真实账号、工作凭据或私人资料。
- 在临时用户目录用模拟客户端核对[连接流程](agents.md)，测试取消、无安装、配置冲突和不同权限。演示库和只读库只应返回示例，不能写入配置或测试模型。
- 以合成数据检查[知识整理](journal.md#让助手定时总结)的全量分页、跨日、重复提交、确认前原文变更与版本恢复，用模拟接口检查云端关闭、本机回退、引用失败以及密钥不落入库文件或备份。
- 用[治理演示](governance.md#三分钟体验)检查一键处理三条、整批撤销、引用变化后的问答暂停、操作历史的备份与还原。任务运行仅用模拟客户端，验证暂停后重启和跨范围拒绝。检查 `mcp` 三档工具数 8、11、17。
- 使用临时 HOME 和测试库验收[个人助理](assistant.md)。覆盖周历、跨月重复、错过补跑、推迟、完成和撤回共享，用独立 MCP 进程验证私有待办不可读。检查夜间模式、桌面工具栏与权限拒绝路径。不要在 CI 授予麦克风、系统通知、辅助功能权限或操作用户的真实窗口。
- 本机安装 `voice` 后可用合成录音和预先备好的离线模型验证转写。用合成中文图片、混合 PDF 检查页码和原句。权重、录音、用户词表与私人剪藏都不应进入分发文件。
- 用虚构截图核对取字、编辑与选择范围，测试取消、带图预览和移除临时图片。用模拟模型检查外发确认。用模拟回调验证中途停止、超时和失败后不再执行。验证网页、合成点击及嵌入页无法直接调用桌面控制。
- 逐项审查 Git 历史、作者信息、压缩包、截图、锁文件源及构建产物。排除私有路径、内部域名、访问令牌、真实笔记和附件。发布校验和，保留第三方许可证。
- 核对版本号、包名和产品名的可用性以及许可主体。当前 MIT 是仓库提供的开放许可方案，公开前应确认与计划中的商业授权模式一致。参阅 [OSI 的 MIT 文本](https://opensource.org/license/mit)。
- 若要提供付费服务，还需单独完成身份、权限、数据保留、加密与恢复、服务支持和计费验证。此版本不适合直接部署到公网。

## 桌面与恢复验收

在 macOS 上执行[桌面端构建及隐藏窗口测试](desktop.md)，给公开分发的版本补齐 Developer ID 签名和公证。桌面 ZIP 与 Python wheel 分开发行，核对版本一致。按[加密备份文档](encrypted.md)在临时库完成一次加密备份与恢复，核对错误口令和文件损坏均不会生成目标目录。

## 为 Mac 自动更新签署清单

从 0.19.0 起，每个正式 Release 需要发布一个固定名称的 `Jarvis-update.json`。应用从 [GitHub Latest 的固定附件地址](https://docs.github.com/en/repositories/releasing-projects-on-github/linking-to-releases) 读取该清单。草稿与预发布版本不要设为 Latest。

1. 确认版本与 `CHANGELOG.md` 的第一个二级标题一致。该节正文会以纯文本显示在更新弹窗里。使用简短条目。核对中英文安装命令、应用名和同版本的 wheel。
2. 在本机受保护的发布目录保管 Ed25519 密钥，并离线备份。默认位置是 `~/Library/Application Support/Jarvis Release/ed25519.key`。不要提交、粘贴或上传密钥，也不要在每次发版时重新生成。项目已有公钥的情况下更换密钥会令旧客户端无法验证更新。
3. 在独立的空发布目录中准备最终的 `Jarvis-X.Y.Z-release.zip`，确认包含同版本的桌面 ZIP 和 wheel。使用安装了 crypto 扩展的环境执行 `.venv/bin/python scripts/sign_update.py dist/Jarvis-X.Y.Z-release.zip`。脚本核对内置公钥和版本，生成同目录下的签名清单。签署后不要再改包。
4. 上传完整包、Mac 包、wheel、源码、示例、校验清单和签名清单。核对标签的确切提交，发布后回下载清单、完整包和其余附件，并从临时旧版环境演练升级与回退。签名清单引用完整包摘要，应独立于完整包发布。
5. 独立分发的 fork 须在首次构建前改用自己的 Releases 地址，在私有目录运行 `.venv/bin/python scripts/sign_update.py --init` 生成自己的密钥，并将打印的公钥写入 `macos/Info.plist` 的 `JarvisUpdatePublicKey`。同时更新跳转域名和路径测试。
