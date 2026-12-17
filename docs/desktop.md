# Jarvis 桌面端 · macOS

桌面端在原生窗口中打开本地知识库，复用 Web 客户端的编辑器、图谱和资料导入。支持 macOS 13 及以上版本，通用包包含 Apple Silicon 和 Intel 两种架构。应用本身不包含 Python 环境、知识库或模型。

## 首次启动

1. 按项目 README 安装同版本的 Jarvis wheel。默认查找 `~/.jarvis-env/bin/jarvis`，也可以使用源码安装后的 `.venv/bin/jarvis`。
2. 用下方的[安装和升级](#安装和升级)命令安装，在「应用程序」中打开带版本号的 Jarvis。若选择手动安装，解压 ZIP 后将应用移到「应用程序」，自行检查并收起旧版。
3. 第一次打开时选择知识库根目录。试用时可新建空目录。找不到默认命令时，选择已安装环境里的 `bin/jarvis`。仅选择自己信任的可执行文件。
4. 把资料拖到侧栏导入区，或用「导入」选择文件。在「知识问答」区拖放文件或粘贴截图会添加到当前问题。详见[附件、静态 HTML 和图片](multimodal.md)。下载原件时建议使用新文件名。

按 ⌘K 搜索、⌘J 新建笔记、⌘R 重新连接。⌘W 关闭窗口并退出应用，⌘Q 同样可退出。打开外部网页链接前会先询问，确认后交给默认浏览器。

## 安装和升级

从 0.13.0 起，窗口控制、页面标题和操作按钮位于同一排。可从空白处拖动窗口。桌面 ZIP、应用文件和「关于」菜单显示桌面版本，例如 `Jarvis 0.15.0.app`。侧栏底部和知识库设置显示服务版本。升级前请先保存工作、退出桌面端，更新同一 Python 环境中的 wheel。若你另行启动了本地服务，请重新启动它。

解压完整包，进入含有 `SHA256SUMS` 的目录。按[安装步骤](multimodal.md#运行这个版本)安装同版本 wheel 后运行以下命令。示例使用 0.15.0，使用[其他发布包](https://github.com/sunnyhuihui/jarvis/releases)时替换对应版本号。安装器会将应用放在 `~/Applications/`。桌面预览采用临时签名，尚未经过 Apple 公证。

```sh
shasum -a 256 -c SHA256SUMS
"$HOME/.jarvis-env/bin/python" macos/install.py Jarvis-0.15.0-macos-universal.zip
open "$HOME/Applications/Jarvis 0.15.0.app"
```

如果你使用其他虚拟环境，把命令中的 Python 路径改为相应环境的 `bin/python`。

- 安装器核对应用标识、版本和签名，遇到更高版本或其他程序占用目标路径时停止。重复安装同一个 ZIP 不会新增应用。
- 升级前先将 `~/Applications/` 中匹配的旧版及 `Jarvis-版本号/Jarvis.app` 备份到 `~/Library/Application Support/Jarvis/desktop-backups/`。备份为 ZIP，可手动解压取回旧程序。安装过程不修改笔记、会话、命令行环境或登录配置。
- 安装器只管理当前用户的应用目录。若系统搜索仍列出多个 Jarvis，请在访达中核对实际位置。检查下载目录、构建目录和系统级 `/Applications/` 中手动解压的副本，确认属于本项目后再处理。

## 识别资料与运行任务

- 此版本的通用桌面包内含已签名的本机 Vision 识别程序。桌面端启动新服务时会传入组件路径。复用已有服务时，以该服务可用的组件为准。参阅[导入说明](import.md)。
- 「智能整理」的一键治理无须模型。点「让 Agent 整理」可以把预览后的资料按批交给 Codex 或 WorkBuddy，关闭页面不会取消已发送的批次。由桌面端启动服务时，退出前请先暂停任务，等待当前批次结束。重新打开后，需再次同意发送才能继续。

## 本机配置

按 ⌘, 可在访达中找到 `~/Library/Application Support/Jarvis/desktop.json`。也可在首次启动前手动创建。修改后退出并重新打开应用。路径支持绝对路径及 `~/`，库目录必须已存在。

```json
{
  "executable": "~/.jarvis-env/bin/jarvis",
  "vault": "~/Jarvis",
  "port": 7731
}
```

需要本地语义检索时，在安装 `semantic` 扩展并备好模型后添加 `"embeddings": "~/models/bge-small-zh-v1.5"`。此设置只用于桌面端启动的新进程。不要把本机配置和真实路径打包到发布物中。

## 服务与隐私

- 桌面端仅连接 `http://127.0.0.1` 上的配置端口。通过 `/api/desktop` 核对库目录指纹，拒绝演示库、其他库和不兼容的旧服务。目录指纹用于避免误连，不能代替身份认证。请在可信的单用户设备上使用。
- 端口空闲时，应用会直接执行配置的 `jarvis --vault … serve --port …`。正常退出时只停止它启动的子进程。经该进程访问知识库的浏览器也会断开。已有同库服务会被复用，退出桌面端不会将其关闭。
- 在可写库点击 Jarvis 标志，可[连接助手](agents.md)、复制[知识整理](journal.md#让助手定时总结)提示词或[配置问答模型](models.md)。桌面窗口连接本机服务，允许云端问答后，本机服务会向 DeepSeek 发送问题及入选摘录。
- 如果需要持续收件、只读浏览或用本机模型提炼资料，先根据 README 用相应选项启动同一库、同一端口的服务，再打开应用。Agent 仍可通过独立 CLI 读写 Markdown。
- 桌面端使用非持久化 WebKit 会话，沿用本机服务的数据存储和备份策略。卸载应用不会清理库目录。删除配置文件后，下次启动会重新选择目录。

## 从源码构建和验证

使用具有 Swift 编译器和 macOS SDK 的 Xcode Command Line Tools，在项目根目录运行以下命令。构建脚本从 `pyproject.toml` 读取版本，在临时目录签名和校验，输出目录只生成带版本号的 ZIP。已有同名 ZIP 时请另选输出目录。

```sh
bash macos/build.sh output/desktop
version="$(.venv/bin/python -c 'from jarvis import __version__; print(__version__)')"
package="output/desktop/Jarvis-$version-macos-universal.zip"
```

先按项目 README 构建客户端和安装依赖。测试在临时目录验证版本、重复安装和旧版迁移，然后用临时库和隐藏的 WebKit 窗口检查治理、任务、长期记忆、个人画像与知识变化、文件输入、二进制下载、同名目录识别和服务退出。第二种方式可以单独验证已安装的 wheel。

```sh
.venv/bin/python macos/test.py "$package"
python3 macos/test.py "$package" "$HOME/.jarvis-env/bin/jarvis"
```

本地构建默认采用临时签名。来自网络的安装包可能被 macOS 阻止，请勿关闭系统安全检查。面向公众分发前，应使用发布方的 Developer ID 签名、完成 Apple 公证，再在独立设备上测试安装、系统文件选择器及权限提示。可先在本机直接从源码构建试用。
