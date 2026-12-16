# 离线翻译 · Windows 11 x64 公开预览

文件版本 **1.0.0.2**。使用时只在本机进行英文 OCR 和英译中。

1. 完整解压到一个可写的新目录。在联网的 Windows 11 x64 上双击 `Prepare.cmd`，等窗口显示 Ready。这一步下载固定版本的 Python 和推理所需的 wheel，并核对 SHA-256。模型随本压缩包提供。
2. 打开 `App\ChenTranslate.exe`，按 **Ctrl + F8** 框一句英文。下次直接运行 EXE。首次载入模型可能要多等几秒。
3. 断网机可使用在别处准备好的完整目录，或带齐上游缓存后用 `Prepare.ps1 -Offline -Cache` 准备。Windows 需有微软 VC++ v14 x64 运行库。详见同目录 `USAGE.md`。

滚动页面、全屏游戏、测试记录和退出方式见 `USAGE.md`。翻译还会漏读和错译，已知误差及人工评分见 `QUALITY.md`。本次按预览版分发。

介质内的 `FILES.sha256` 记录首次准备前的内容。`LICENSE`、`NOTICE` 和 `THIRD_PARTY.md` 说明项目及随包组件许可。
