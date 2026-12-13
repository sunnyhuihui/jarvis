# Jarvis 桌面端 · macOS

桌面端在原生窗口中打开本地知识库，复用 Web 客户端的编辑器、图谱和资料导入。支持 macOS 13 及以上版本，通用包包含 Apple Silicon 和 Intel 两种架构。应用本身不包含 Python 环境、知识库或模型。

## 首次启动

1. 按项目 README 安装同版本的 Jarvis wheel。默认查找 `~/.jarvis-env/bin/jarvis`，也可以使用源码安装后的 `.venv/bin/jarvis`。
2. 解压桌面 ZIP，将 `Jarvis.app` 拖入「应用程序」，或直接使用本机从源码构建的应用。
3. 第一次打开时选择知识库根目录。试用时可新建空目录。找不到默认命令时，选择已安装环境里的 `bin/jarvis`。仅选择自己信任的可执行文件。
4. 把资料拖入窗口，或用「导入」选择文件。资料详情里的「下载原件」会打开系统保存面板，建议使用新文件名。

按 ⌘K 搜索、⌘J 新建笔记、⌘R 重新连接。⌘W 关闭窗口并退出应用，⌘Q 同样可退出。打开外部网页链接前会先询问，确认后交给默认浏览器。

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
- 在可写库点击 Jarvis 标志，可[连接助手](agents.md)、复制[每日整理](journal.md#让助手定时总结)提示词或[配置问答模型](models.md)。桌面窗口连接本机服务，允许云端问答后，本机服务会向 DeepSeek 发送问题及入选摘录。
- 如果需要持续收件、只读浏览或用本机模型提炼资料，先根据 README 用相应选项启动同一库、同一端口的服务，再打开应用。Agent 仍可通过独立 CLI 读写 Markdown。
- 桌面端使用非持久化 WebKit 会话，沿用本机服务的数据存储和备份策略。卸载应用不会清理库目录。删除配置文件后，下次启动会重新选择目录。

## 从源码构建和验证

使用具有 Swift 编译器和 macOS SDK 的 Xcode Command Line Tools，在项目根目录运行以下命令。构建脚本从 `pyproject.toml` 读取版本，保留已有应用及 ZIP，重复构建时请指定新的输出目录。

```sh
bash macos/build.sh output/desktop
codesign --verify --strict output/desktop/Jarvis.app
xcrun lipo -archs output/desktop/Jarvis.app/Contents/MacOS/Jarvis
```

构建时会在系统临时目录验证应用以及解压后的 ZIP。云同步文件夹可能给应用增加访达元数据并导致严格校验失败。请在未同步的本地目录解压 ZIP 后验证。

先按项目 README 构建客户端和安装依赖，再运行下列验证。测试会新建临时库并使用隐藏的 WebKit 窗口，检查页面、文件输入、二进制下载、同名目录识别和服务退出。第二种方式可以单独验证已安装的 wheel。

```sh
.venv/bin/python macos/test.py output/desktop/Jarvis.app
python3 macos/test.py output/desktop/Jarvis.app "$HOME/.jarvis-env/bin/jarvis"
```

本地构建默认采用临时签名。来自网络的安装包可能被 macOS 阻止，请勿关闭系统安全检查。面向公众分发前，应使用发布方的 Developer ID 签名、完成 Apple 公证，再在独立设备上测试安装、系统文件选择器及权限提示。可先在本机直接从源码构建试用。
