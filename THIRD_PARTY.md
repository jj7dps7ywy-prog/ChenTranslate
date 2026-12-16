# 第三方软件、模型与分发范围

离线翻译的 Apache-2.0 许可证适用于项目自己的代码和文档。下表按实际分发方式列出第三方内容。修改或另行分发时请保留组件自己的许可证、版权与通知。

| 组件 | 本版用途与来源 | 随附说明 |
| --- | --- | --- |
| Index-Translate-2B Q6_K | Index Team 发布的 GGUF，用于英文到中文的本地推理。权重固定在提交 `3a0eca6ce931d88d00614d427ab3ed8ff0743902`。 | 模型卡标 Apache-2.0，许可随预览包保留。[固定版本](https://huggingface.co/IndexTeam/Index-Translate-2B-GGUF/tree/3a0eca6ce931d88d00614d427ab3ed8ff0743902) |
| PP-OCRv5 mobile ONNX | PaddleOCR 的检测及英文识别模型，由 RapidAI 发布的 v3.10.0 模型目录取得。程序自有 Python 工作进程负责排版、推理和后处理。 | 保留 RapidOCR 作者版权与 Apache-2.0 文本。[RapidOCR 模型表](https://github.com/RapidAI/RapidOCR/blob/main/python/rapidocr/default_models.yaml) · [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) |
| OPUS-MT en→zh，Argos 1.9 | 原模型作者为 Jörg Tiedemann、Santhosh Thottingal，出处为 EAMT 2020 的 OPUS-MT。Argos Open Tech 提供转换包。本版取用推理文件、分词器及原 README，未使用包内的 Stanza 分词目录。 | 此具体包的 README 将原 OPUS 权重标为 CC BY 4.0，保留两位作者署名及转换来源。[Argos 包索引](https://github.com/argosopentech/argospm-index/blob/main/index.json) · [维护者说明](https://community.libretranslate.com/t/model-licenses-for-argos-translate/2442) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| llama.cpp b11193 | ggml-org 的 Windows x64 Vulkan 版本。预览包选取其服务、CPU/Vulkan 后端与所需 DLL。 | 保留 llama.cpp MIT 和发行包自带的 LLVM OpenMP 许可。[上游发行版](https://github.com/ggml-org/llama.cpp/releases/tag/b11193) |
| CPython 3.13.17、15 个 Python wheel | 首次准备工具从 python.org 与 PyPI 获取官方 Windows x64 文件。版本、字节数、SHA-256 和精确地址见源码的 `tools/runtime-lock.json`，发布包中同名。 | 保留上游包内的许可证和第三方通知。CTranslate2 4.6.3 为 MIT，SentencePiece 0.2.1 为 Apache-2.0。原生 wheel 含其他组件，如 OpenCV 的 FFmpeg DLL、CTranslate2 的 NVIDIA 和 Intel 库，另按供应方条款使用。[CPython](https://www.python.org/downloads/release/python-31317/) · [OpenCV wheel](https://github.com/opencv/opencv-python) · [CTranslate2](https://github.com/OpenNMT/CTranslate2/blob/v4.6.3/LICENSE) · [SentencePiece](https://github.com/google/sentencepiece/blob/v0.2.1/LICENSE) |
| Microsoft Visual C++ v14 x64 | Windows 目标机的系统先决条件，微软独立提供。 | 使用微软官方分发的安装程序。[下载说明](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist/) |

可公开的 Release 资产由构建脚本从明确的文件清单生成。项目不把安装后的 Python 环境或测试者的数据作为公开附件。准备完成后，上游组件及其随附通知保存在本机的 `App/runtime`，包内的模型、推理器许可见 `App/licenses`、`App/models` 和 `vendor/llama`。

Minecraft 的本机语言资源按需从玩家已安装的游戏读取。游戏资源和测试者的真实截图未收入公开仓库。相关产品名称仅用于说明兼容范围。
