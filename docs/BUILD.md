# 从源码构建与验证

构建目标为 Windows 11 x64。准备 64 位 Python 3.11 或更新版本，以及系统自带的 Windows PowerShell、.NET Framework 4.x 的 x64 C# 编译器和系统 WinMetadata。执行脚本的当前目录为仓库根目录。用户运行程序时使用的嵌入式 Python 固定为 3.13.17，开发用的 Python 可以另外安装。

## 构建同款预览包

```powershell
py -3.13 tools/build_public.py --zip
```

默认从官方模型仓、Argos 和 llama.cpp 的上游地址取得固定资产，并按 `tools/assets.sha256` 逐件比对。若已有解压过的本版 Release 或离线缓存里的旧包，可复用其 `App` 文件夹构建，省去重新下载权重。例如：

```powershell
py -3.13 tools/build_public.py --assets 'E:\ChenPreview\App' --output '.\out-preview' --zip
```

两种方式的构建脚本都会复制项目的 17 个 Python 工作文件，重新计算它们的 SHA-256，将它们与固定依赖的关键哈希一起嵌入 C# 程序。输出包括完整发布目录、一个同名 ZIP 和 `SHA256SUMS.txt`。使用新的输出目录可防止覆盖上一次构建。编译器时间戳或 ZIP 时间戳可以使重新构建的外层文件哈希变化。每次发布应提供当次生成的校验文件。

在生成的发行目录双击 `Prepare.cmd`，或者在有缓存时执行 `.\Prepare.ps1 -Offline -Cache 'E:\ChenTranslate-cache'`。完成后执行 `.\App\ChenTranslate.exe`。直接运行仓库原有的 `build.ps1` 只编译开发外壳；`tools/build_public.py` 会选择正确的 1.0.0.2 打包配置并装配所需文件。

## 运行公开测试

先准备上述运行环境。在**源码仓库根目录**执行下列命令，将第一行改为刚准备好的发行目录。使用 `-B` 可避免写入字节码缓存。

```powershell
$app = 'E:\ChenPreview\App'
& "$app\runtime\python.exe" -B -X utf8 -c "import sys,unittest;sys.path.insert(0,'.');suite=unittest.defaultTestLoader.discover('tests',pattern='test_*.py');sys.exit(not unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful())"
```

公开测试使用自造文本、模拟模型返回和合成图像，检查列顺序、表格、复选框、专名、数字、长句校验、分块重试与模型进程回收。历史内部 247 项还包含依赖私有实机截图和旧介质目录的用例，二者数量、用途不同。验证桌面交互时，可另取自己有权使用的截图和测试记录。

### 2026-11-29 发布准备实测

在本机用公开源码和固定资产重新编译了文件版本 1.0.0.2，核对最终 ZIP 的 69 个条目及其清单。从新解压的目录联网获取运行库、使用 16 件上游原文件离线准备，两条路径均完成了关键文件校验。使用新安装的解释器运行公开套件，208 项全部通过。

另将一张自制英文句子图送入桌面应用使用的工作进程。OCR 完整读出 `The library will open at nine tomorrow.`，2B 通过 Vulkan 返回「图书馆明天九点开放。」，单独启用的备用引擎返回「图书馆明天九点开馆。」这次检查的是打包和恢复后的调用链。完整翻译质量和全屏实机的证据范围见 [质量记录](QUALITY.md)。

## 目录导航

| 位置 | 维护内容 |
| --- | --- |
| `ScreenText.cs`、`TranslationWindow.cs`、`SelectionHotkey.cs` | 主程序、工作进程调度、圈选和快捷键 |
| `Live*cs`、`WindowSelectionCapture.cs`、`MinecraftSelectionFallback.cs`、`capture/` | 实时采集、定位跟踪、全屏取帧与游戏后备 |
| `TranslationSurface.cs`、`SubtitleWindow.cs`、`DockSettingsMenu.cs` | 停靠栏、字幕、设置和交互 |
| `english_ocr.py` | 检测、识字、逐行逐列重组和图像证据 |
| `translate.py`、`offline_models.py`、`candidate_layout.py` | 本机请求协议、模型进程和分块翻译 |
| `screen_terms.py`、`source_*spans.py`、`*fidelity*.py` | 按语境处理术语，核对数字、操作、原文信息及返回段落 |
| `BetaTestRecorder.cs`、`ReleaseIntegrity.cs` | 用户自愿开启的测试记录，打包文件启动校验 |
| `tools/`、`third_party/`、`tests/` | 独立构建、固定依赖与许可，以及可公开的回归用例 |

若更换模型、推理库或 OCR 权重，应重新核对许可和来源、更新哈希，再运行回归。构建时复用已验证的公开资产，不需要旧开发机的脚本、账号、桌面路径或测试数据。
