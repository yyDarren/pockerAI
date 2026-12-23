# 翎问 WingQuery

翎问是一款 Windows 桌面知识库问答助手。它可以调用本地大模型或远程服务，结合临时上传的附件以及已导入的技术资料回答问题。界面使用 PyQt5 开发，长期资料由独立的知识库服务器加工，客户端负责导入和检索。

## 业务功能

| 功能 | 说明 |
| --- | --- |
| 大模型对话 | 支持本地 Qwen3 14B 文本模型、带视觉投影的 Qwen3-VL 4B，以及 OpenAI 兼容的远程模型。模型回复实时显示。 |
| 技能知识库 | 按技能组织资料。提问时从选中的技能中离线检索最相关的最多 5 个片段，并将可用片段交给模型参考。 |
| 引用溯源 | 点击回答中的 `[知识1]` 可查看资料名称和片段原文。`[知识1][知识3]` 中的每条引用可以单独打开。 |
| 文件和图片问答 | 支持上传文档、表格和图片，用于当前会话中的总结、分析和追问。 |
| 会话管理 | 支持新建会话、查看和删除历史、复制回复，以及开关上下文。模型返回思考内容时，会在正式回答上方单独展示，生成结束后自动折叠，点击「思考过程」可重新展开。 |

## 启动软件

### 源码版

1. 准备 Windows 64 位 Python 环境并安装 `requirements.txt` 中的依赖。已有 `nlp_env` 可以直接使用；需要显卡加速时，环境里的 `llama-cpp-python` 须支持对应的显卡后端。
2. 将本地 GGUF 模型放入工程的 `weights/`，在 `configs/config.ini` 的 `[model]` 段填写路径。使用技能检索时，也将 BGE 模型放在该目录下。
3. 双击 `start.bat`。脚本默认使用 `%USERPROFILE%\nlp_env\Scripts\python.exe`，也可通过环境变量 `NLP_ENV_PYTHON` 指定解释器的完整路径。

在工程目录中也可以用 PowerShell 启动。

```powershell
& "$env:USERPROFILE\nlp_env\Scripts\python.exe" -X utf8 main.py
```

### 打包版

1. 将成品目录完整复制到目标电脑，保留 `pockerAI.exe` 和同级的 `_internal/`。成品目录需要可写，以便保存配置、会话和日志。
2. 将 GGUF、视觉投影及 BGE 模型按需放入 `_internal/weights/`，并编辑 `_internal/configs/config.ini`。
3. 双击 `pockerAI.exe`。首次启动按提示输入授权码。有效期内重启可以直接进入，续期在「设置 → 授权管理」中完成。

## 使用方法

### 对话、附件和图片

1. 在输入框下方选择模型、设置是否启用上下文。有可用的知识库时，可以同时勾选多个技能。
2. 输入问题，按 `Enter` 发送，按 `Shift + Enter` 换行。生成中仍可输入新问题，有草稿时再次发送会终止上一条生成并提交新问题。输入框为空时，按 `Enter` 或点击暂停按钮可保留已输出的内容并停止生成。
3. 通过「上传附件」选择文件，也可以直接拖入输入框。可以只发送附件，由模型总结文档或分析图片。提交图片前请选用带视觉投影的本地 Qwen3-VL，或支持图片输入的远程模型。

每次最多上传 5 个附件，每个不超过 20 MiB。支持 TXT、Markdown、LOG、CSV、TSV、JSON、PDF、DOCX、XLSX，以及 PNG、JPEG、WebP 和静态 GIF。单张图片最多 4,000 万像素。

客户端提取 PDF 的文字层、DOCX 的正文和表格、XLSX 的单元格内容。单份文件最多提取 12 万字符，PDF 最多 200 页，XLSX 每张表最多 10,000 行和 100 列。扫描件可先在知识库服务器进行 OCR，或转成图片后使用视觉模型提问。

选择远程模型时，本次请求使用的问题、历史上下文、图片、附件文字和知识库片段会按模型能力和上下文预算发送到所选服务。

### 添加远程模型

1. 打开「设置 → 常规设置 → 添加服务」。
2. 填写服务名称、兼容 OpenAI 的 API 地址和所需的 API Key，例如 `http://127.0.0.1:8000/v1`。也可以填写完整的 `/chat/completions` 地址。
3. 点击「获取模型」，保存服务及配置。回到对话页，从模型下拉框选择服务返回的模型。修改 API 地址或 API Key 后需要重新获取模型。

### 导入和使用技能知识库

1. 在同级的 `pockerAIServer` 工程启动 Flask 工作台，上传资料，填写自定义技能名称和切片长度，默认每片 320 tokens。核对解析和切片结果，可在网页上修正后导出 `.kbpack`。服务器可处理扫描 PDF 的 OCR。参见[知识库服务器使用说明](../pockerAIServer/README.md)。
2. 在客户端打开「设置 → 知识库 → 导入已处理知识包」，选择服务器导出的 `.kbpack` 或 `.sqlite3`。导入会增量合并，并跳过同技能下同名、内容一致的资料。
3. 回到对话页，在模型选择右侧的「技能」下拉框勾选需要检索的资料范围，再提交问题。有资料的技能才会出现，新建会话会清除勾选。
4. 展开回答上方的「思考过程」可查看知识库检索来源，也可以点击正文中的知识引用编号预览片段。

服务器负责资料解析、切片和向量化。导入后，客户端在 CPU 上用 `bge-large-zh-v1.5` 将实时问题转为向量，直接查询本地 `data/knowledge.sqlite3`，无需连接知识库服务器。客户端和服务器应使用同一套 BGE 权重。客户端的 BGE 目录需包含 `config.json`、`tokenizer.json` 和 `model.safetensors`。

## 主要配置

### 配置和数据路径

| 用途 | 源码版 | 打包版，以 EXE 所在目录为基准 |
| --- | --- | --- |
| 配置和授权 | `configs/config.ini` | `_internal/configs/config.ini` |
| GGUF 和视觉投影 | `weights/` | `_internal/weights/` |
| BGE 模型 | `weights/bge-large-zh-v1.5/` | `_internal/weights/bge-large-zh-v1.5/` |
| 历史会话和图片 | `data/conversations.json`、`data/images/` | `data/conversations.json`、`data/images/` |
| 知识库索引 | `data/knowledge.sqlite3` | `data/knowledge.sqlite3` |
| 本地推理日志 | `logs/model.log` | `logs/model.log` |

### 界面、本地模型和回答参数

以下是 `config.ini` 的配置示例。修改 `title` 后重启程序即可更新主窗口标题，授权窗口也会使用该名称。

```ini
[ui]
title = 翎问 WingQuery · 本地知识库问答助手

[model]
path = weights/Qwen3-14B-Q4_K_M.gguf
device = auto
n_ctx = 8192
n_threads = 0

[chat]
max_tokens = 4096
temperature = 0.7
use_context = True
system_prompt = 你是一个友好、严谨的中文助手。请直接回答用户的问题，不要编造事实。

[license]
validity_months = 3
warning_days = 7
```

| 配置项 | 用途 |
| --- | --- |
| `[ui]` `title` | 界面标题。旧配置未填写时显示「本地智能助手 · PockerAI」。 |
| `[model]` `path` | GGUF 模型文件，支持绝对路径。`weights/` 相对源码目录或打包后的 `_internal/`。 |
| `[model]` `mmproj_path` | Qwen3-VL 的视觉投影文件路径。使用图像输入时需配套投影文件。 |
| `[model]` `device` | `auto` 优先使用可用显卡，显存不足时尝试减少 GPU 加载层数，其余层放在 CPU，显卡加载失败时回退到 CPU。`cpu` 强制使用 CPU。 |
| `[model]` `n_ctx` 和 `n_threads` | 模型上下文长度及 CPU 线程数。`n_threads = 0` 由程序选择线程数。 |
| `[chat]` `max_tokens` 和 `temperature` | 最大输出长度和回答温度。最大输出可在设置页修改，上限为 8,192，且不能超过 `n_ctx` 的一半。 |
| `[chat]` `use_context` 和 `system_prompt` | 是否在请求中携带历史对话，以及发送给模型的系统提示词。模型和技能选择也由程序写回该段。 |
| `[license]` `validity_months` 和 `warning_days` | 新授权或续期的有效月数，以及到期提醒提前天数。授权记录由程序更新。 |

切换到 Qwen3-VL 4B 时，将 `path` 改为 `weights/Qwen3VL-4B-Instruct-Q4_K_M.gguf`。如未填写 `mmproj_path`，程序会在这个 GGUF 的同级目录查找 `mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf`。未找到投影文件时仍可进行文本对话。切换完成后，选择「本地模型」并点击「重新加载本地模型」，或重启软件。

### 远程服务配置

建议在设置页添加远程服务，程序会保存为独立的 `[remote:服务标识]` 段。以下示例中的模型 ID 应填写服务实际返回的名称。

```ini
[remote:example-service]
name = 内网模型服务
base_url = http://127.0.0.1:8000/v1
api_key =
models = ["your-model-id"]
context_window = 32768
image_upload_mode = auto
```

`context_window` 用于估算可发送的历史和附件内容。`image_upload_mode` 可设为 `auto`、`compat` 或 `normal`，依次表示按地址自动选择、强制兼容上传和常规上传。`api_key` 保存在本机的配置文件中。

## 打包与分发

构建环境需要先安装 `requirements-build.txt`。在工程目录中使用 `main.spec` 生成 `dist/main/pockerAI.exe`。

```powershell
& "$env:USERPROFILE\nlp_env\Scripts\python.exe" -m pip install -r requirements-build.txt
& "$env:USERPROFILE\nlp_env\Scripts\python.exe" -m PyInstaller --noconfirm main.spec
```

也可使用 `build_exe.bat --target-root D:\PockerAI-builds`。该入口通过 `PockerAI.spec` 生成 `dist/<构建时间>/PockerAI/`，并使用 `default_config.ini` 初始化配置。可追加 `--check` 仅检查构建环境，或用 `--model` 指定初始配置引用的 GGUF 文件名。

分发时复制整个成品目录，再单独部署 GGUF、视觉投影和 BGE 权重。初始配置包含界面标题、本地模型参数及授权期限，远程服务、授权凭据和历史会话由目标电脑单独配置或生成。目标电脑需安装支持所用加速后端的显卡驱动。

## 工程结构

| 文件或目录 | 职责 |
| --- | --- |
| `main.py`、`start.bat` | 启动客户端，初始化界面和授权流程。 |
| `pocker_ai/window.py`、`widgets.py`、`settings.py` | 对话主界面、回复与引用展示、配置弹窗。 |
| `pocker_ai/config.py`、`paths.py` | 读取和保存 INI，解析源码版和打包版路径。 |
| `pocker_ai/backend.py`、`remote_llm.py`、`workers.py` | 本地模型子进程、远程服务调用和流式推理任务。 |
| `pocker_ai/knowledge.py`、`knowledge_ui.py` | 知识包导入、技能管理、问题向量化和本地检索。 |
| `pocker_ai/attachments.py`、`image_files.py`、`history.py` | 文档提取、图片缓存、会话和上下文管理。 |
| `main.spec`、`PockerAI.spec`、`scripts/build_exe.py` | Windows 文件夹版构建和发布配置。 |
